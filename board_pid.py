"""飞控 PID 参数专用短连接。仅读取三轴增益，每次只允许写一个已核实的浮点参数。"""
from datetime import datetime
from pathlib import Path
import json
import hashlib
from uuid import uuid4
import math
import struct
import time
import serial
from serial.tools.list_ports import comports
from pymavlink.dialects.v20 import ardupilotmega as mav

FAMILIES = {mav.MAV_AUTOPILOT_PX4:'PX4', mav.MAV_AUTOPILOT_ARDUPILOTMEGA:'ArduPilot'}
AXES = [('横滚','ROLL','RLL'),('俯仰','PITCH','PIT'),('偏航','YAW','YAW')]
FIELDS = ('角度 P','角速度 P','角速度 I','角速度 D')
MULTI = {mav.MAV_TYPE_QUADROTOR,mav.MAV_TYPE_HEXAROTOR,mav.MAV_TYPE_OCTOROTOR,
         mav.MAV_TYPE_TRICOPTER,mav.MAV_TYPE_COAXIAL}
SCHEMA='FlyScope.boardPID.1'


def mapping(family):
    if family not in FAMILIES.values():
        raise ValueError('无法识别固件')
    for name,px,ap in AXES:
        for i,field in enumerate(FIELDS):
            if family=='PX4':
                key=f'MC_{px}_P' if not i else f'MC_{px}RATE_{field[-1]}'
            else:
                key=f'ATC_ANG_{ap}_P' if not i else f'ATC_RAT_{ap}_{field[-1]}'
            yield key,name,field


def real32(v):
    if type(v) not in (float,int) or not 0<=v<=3.4028234e38:
        raise ValueError('增益必须是有限的非负浮点数')
    result=struct.unpack('<f',struct.pack('<f',v))[0]
    if v and not result:
        raise ValueError('数值过小，无法表示')
    return result


def fmt(value):
    # 保留足够数字使编辑框未更改时能精确回到同一个 float32。
    for n in range(1,10):
        text=format(value,f'.{n}g')
        if float(text)<=3.4028234e38 and real32(float(text))==value:
            return text
    return str(value)


def version(info):
    x=info['version']
    return '.'.join(str((x>>i)&255) for i in (24,16,8)) if x else '版本未知'


def snapshot(info,values,kind='backup'):
    return dict(format=SCHEMA,created=datetime.now().astimezone().isoformat(),
                device=info,kind=kind,values=values.copy())


def write_file(path,data):
    with Path(path).open('x',encoding='utf8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)


def load_file(path):
    data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data,dict) or data.get('format')!=SCHEMA or data.get('kind') not in ('backup','draft'):
        raise ValueError('请选飞控 PID 备份或草稿，不能导入仿真参数或普通实验')
    info=data.get('device')
    if not isinstance(info,dict) or any(type(info.get(k)) is not int for k in ('system','component','version','vehicle')) or not isinstance(info.get('uid'),str):
        raise ValueError('缺少设备信息')
    allowed={k for k,_,_ in mapping(info.get('family'))}
    values=data.get('values')
    if not isinstance(values,dict) or not values or not values.keys()<=allowed:
        raise ValueError('文件含未知或空参数')
    data['values']={k:real32(v) for k,v in values.items()}
    return data


def journal(folder,info):
    token=hashlib.sha256(json.dumps(info,sort_keys=True).encode()).hexdigest()
    return Path(folder)/'recovery'/(token+'.json')


def recovery(folder,data):
    """仅接受写前或预期写后状态，允许在回执丢失后重新读取。"""
    path=journal(folder,data['device'])
    if not path.exists():
        return None,{}
    try:
        state=json.loads(path.read_bytes())
        if state.get('closed') is True:
            return None,{}
        original=Path(folder)/Path(state['file']).name
        saved=load_file(original)
        if (saved['kind']!='backup' or saved['device']!=data['device']
                or hashlib.sha256(original.read_bytes()).hexdigest()!=state['digest']
                or len(saved['values'])!=12):
            raise ValueError()
        if data['values'] not in (state['before'],state['after'],saved['values']):
            raise RuntimeError('检测到记录外的参数变化，已暂停写入和复原，请核对原始备份')
        return original,{k:v for k,v in saved['values'].items() if data['values'][k]!=v}
    except (KeyError,TypeError,ValueError,AttributeError,OSError) as exc:
        raise ValueError('复原记录或原始备份无法验证，已暂停写入') from exc


def checkpoint(folder,info,original,before,after,closed=False):
    path=journal(folder,info)
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.'+uuid4().hex+'.tmp')
    write_file(temp,dict(file=original.name,digest=hashlib.sha256(original.read_bytes()).hexdigest(),
                         before=before,after=after,closed=closed))
    temp.replace(path)


class Session:
    def __init__(self,port):
        self.port=port
        self.tx=mav.MAVLink(port,srcSystem=255,srcComponent=190)
        self.tx.robust_parsing=True
        self.info=None
        self.last_hb=0
        self.armed=None
        self.pending=False
        self.backup=None

    def accept(self,msg):
        target=(msg.get_srcSystem(),msg.get_srcComponent())
        if msg.get_type()=='HEARTBEAT' and target[1]==1 and msg.autopilot in FAMILIES and target[0]:
            if self.info and (self.target!=target or self.info['family']!=FAMILIES[msg.autopilot] or self.info['vehicle']!=msg.type):
                raise ValueError('发现不同飞控心跳，已停止')
            if not self.info:
                self.target=target
                self.info=dict(family=FAMILIES[msg.autopilot],system=target[0],component=target[1],
                               vehicle=msg.type,uid='',version=0)
            self.armed=bool(msg.base_mode & mav.MAV_MODE_FLAG_SAFETY_ARMED)
            self.last_hb=time.monotonic()
            if self.pending and self.armed:
                raise ValueError('已解锁，停止写入')
        return self.info is not None and self.target==target

    def wait(self,kind,timeout,key=None):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            buf=self.port.read(max(1,min(4096,self.port.in_waiting)))
            found=None
            for msg in self.tx.parse_buffer(buf) or []:
                if self.accept(msg) and msg.get_type()==kind and (key is None or msg.param_id==key):
                    found=msg
            if found is not None:
                return found

    def identify(self):
        if not self.wait('HEARTBEAT',3.2):
            raise ValueError('未收到 PX4 或 ArduPilot 的飞控心跳')
        self.tx.command_long_send(*self.target,mav.MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES,0,
                                  1,0,0,0,0,0,0,force_mavlink1=True)
        result=self.wait('AUTOPILOT_VERSION',1.)
        if not result and self.info['family']=='ArduPilot':
            self.tx.autopilot_version_request_send(*self.target,force_mavlink1=True)
            result=self.wait('AUTOPILOT_VERSION',1.)
        if result:
            self.info['version']=result.flight_sw_version
            if result.uid:
                self.info['uid']=f'uid:{result.uid:016X}'
            elif any(result.uid2):
                self.info['uid']='uid2:'+bytes(result.uid2).hex()
        if not self.info['uid']:
            for p in comports():
                if p.device==self.port.port and p.serial_number and p.serial_number.strip('0'):
                    self.info['uid']=f'usb:{p.vid}:{p.pid}:{p.serial_number}'
        return self.info

    def get(self,key):
        for _ in range(2):
            self.tx.param_request_read_send(*self.target,key.encode('ascii'),-1,force_mavlink1=True)
            msg=self.wait('PARAM_VALUE',.35,key)
            if msg is not None:
                if msg.param_type==mav.MAV_PARAM_TYPE_REAL32 and math.isfinite(msg.param_value) and msg.param_value>=0:
                    return real32(msg.param_value)
                return None

    def read_all(self):
        values={}
        for key,_,_ in mapping(self.info['family']):
            value=self.get(key)
            if value is not None:
                values[key]=value
        if not values:
            raise ValueError('当前固件未返回可识别的多旋翼增益')
        return values

    def apply(self,baseline,key,value,folder,*,restoring=False):
        info=self.info
        if not info['uid'] or not info['version'] or info!=baseline['device']:
            raise ValueError('板卡或版本不匹配，需重新读取')
        if info['vehicle'] not in MULTI or self.armed is not False:
            raise ValueError('只支持已上锁的多旋翼台架')
        if key not in {k for k,_,_ in mapping(info['family'])} or key not in baseline['values']:
            raise ValueError('未读取该增益')
        value=real32(value)
        if key.endswith('_P') and value==0:
            raise ValueError('禁止把比例增益清零')
        self.pending=True
        values=self.read_all()
        if values!=baseline['values']:
            raise ValueError('飞控当前参数与上次读取不同，请重新读取后再比较')
        if len(values)!=12 or any(v==0 for k,v in values.items() if k.endswith('_P')):
            raise ValueError('必须完整读取 12 项且比例项可复原，未写入')
        if values[key]==value:
            raise ValueError('数值未变化')
        folder=Path(folder)
        folder.mkdir(parents=True,exist_ok=True)
        self.backup=folder/datetime.now().strftime('PID_before_%Y%m%d_%H%M%S_%f.json')
        write_file(self.backup,snapshot(info,values))
        if load_file(self.backup)['values']!=values:
            raise ValueError('无法验证备份，未写入')
        original,diff=recovery(folder,baseline)
        if not diff:
            original=self.backup
        expected={**values,key:value}
        checkpoint(folder,info,original,values,expected)
        if not self.wait('HEARTBEAT',2.5) or self.armed or self.get(key)!=values[key] or time.monotonic()-self.last_hb>1.5:
            raise ValueError('上锁心跳或原值复查失败，未写入')
        event=snapshot(info,values,'change')
        event.update(key=key,requested=value,action='复原' if restoring else '写入',
                     backup=self.backup.name,original=original.name,verified=False)
        audit=folder/'history'/self.backup.name
        audit.parent.mkdir(exist_ok=True)
        write_file(audit,event)
        if time.monotonic()-self.last_hb>1.5:
            raise ValueError('心跳已过期，未发送')
        self.tx.param_set_send(*self.target,key.encode('ascii'),value,mav.MAV_PARAM_TYPE_REAL32,force_mavlink1=True)
        echo=self.wait('PARAM_VALUE',1.3,key)
        if echo is None or echo.param_type!=mav.MAV_PARAM_TYPE_REAL32 or echo.param_value!=value:
            raise ValueError('未收到一致回执，实际值待复查')
        time.sleep(.25)
        if self.get(key)!=value:
            raise ValueError('写后读回失败，请重新读取')
        if self.read_all()!=expected:
            raise ValueError('写后全量复查不一致，请重新读取')
        checkpoint(folder,info,original,expected,expected,closed=expected==load_file(original)['values'])
        event.update(verified=True,readback=value)
        temp=audit.with_suffix('.tmp')
        write_file(temp,event)
        temp.replace(audit)
        return expected

    def restore(self,baseline,confirmed,folder):
        if self.info!=baseline['device']:
            raise ValueError('板卡或版本不匹配，需重新读取')
        original,diff=recovery(folder,baseline)
        if not diff or diff!=confirmed:
            raise ValueError('复原清单已变更，请重新读取')
        target=load_file(original)['values']
        current=baseline
        for key,value in diff.items():
            current=snapshot(self.info,self.apply(current,key,value,folder,restoring=True))
        if self.read_all()!=target:
            raise ValueError('最终核对不一致，请重新读取')
        return target
