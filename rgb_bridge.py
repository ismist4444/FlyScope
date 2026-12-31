"""复用经过实测的台架程序，在同一个串口采集遥测并显示实际发送的灯控命令。"""
from collections import deque
from time import monotonic
import serial
from serial.tools import list_ports
from PySide6.QtCore import QThread, Signal
from link import LinkState, KEYS
from rgb_bench.rgb_test import Bench, course_port, LED, RC

EXTRA = {'SR0_RAW_SENS':1, 'SR0_EXTRA1':10}


class MonitorBench(Bench):
    def __init__(self, port, owner):
        super().__init__(port,None)
        self.owner=owner
        self.link=LinkState()
        self.start=monotonic()
        self.extra=set()
        self.pending=deque()
        self.next_read=0
        self.attempted=False
        self.restored=False
        self.stream_ok=False
        self.buffer=deque()

    def stopping(self):
        return self.owner.isInterruptionRequested()

    def note(self,*args):
        if args[0]=='CH5':
            self.owner.status.emit(f'CH5 {args[1]} μs · '+{'blue':'蓝灯 1 闪','green':'绿灯 2 闪','red':'红灯 3 闪'}[args[2]])
        elif args[0].startswith('Final blue'):
            self.owner.status.emit('蓝灯结束 · 熄灯 8 秒后归还控制')
        elif args[0]=='after':
            self.stream_ok=args[2]==0 and args[4]==0

    def override(self,value):
        if value:
            self.attempted=True
        super().override(value)
        if not value:
            self.restored=True
            self.owner.packet.emit('rgb','release',monotonic()-self.start)

    def color(self,name):
        super().color(name)
        self.owner.packet.emit('rgb',name,monotonic()-self.start)

    def stream(self,on):
        if on:
            for name,group in EXTRA.items():
                if self.get(name).param_value==0:
                    self.extra.add(group)
                    self.m.request_data_stream_send(1,1,group,15,1,force_mavlink1=True)
            super().stream(True)
            self.pending.extend(KEYS)
        else:
            self.pending.clear()
            super().stream(False)
            for group in sorted(self.extra):
                self.m.request_data_stream_send(1,1,group,0,0,force_mavlink1=True)
            for name,group in EXTRA.items():
                if group in self.extra and self.get(name).param_value!=0:
                    raise RuntimeError(name+' 未恢复')

    def read(self):
        # 成块解析以避免高频消息积压。所有校验和灯控决定仍由 Bench 同一线程执行。
        if not self.buffer:
            port=self.m.file
            data=port.read(max(1,min(4096,port.in_waiting)))
            self.buffer.extend(self.m.parse_buffer(data) or [])
        if not self.buffer:
            return None
        msg=self.buffer.popleft()
        if (msg.get_srcSystem(),msg.get_srcComponent())!=(1,1):
            return None
        now=monotonic()
        if msg.get_type()=='HEARTBEAT':
            self.hb=now
            self.ready=msg.autopilot==3 and msg.system_status==3 and not msg.base_mode & 160
        before=len(self.link.warnings)
        item=self.link.accept(msg,now-self.start)
        if len(self.link.warnings)>before:
            self.owner.packet.emit('warning',self.link.warnings[-1],now-self.start)
        if item:
            self.owner.packet.emit(*item,now-self.start)
            mag = self.link.magnetic(msg)
            if mag is not None:
                self.owner.packet.emit('mag',mag,now-self.start)
        if self.pending and now>=self.next_read and not self.stopping():
            key=self.pending.popleft()
            if key.endswith('_REV'):
                key+='ERSED'
            self.m.param_request_read_send(1,1,key.encode(),-1,force_mavlink1=True)
            self.next_read=now+.05
        return msg


class RGBReader(QThread):
    packet=Signal(str,object,float)
    status=Signal(str)

    def __init__(self,port):
        super().__init__()
        self.port=port
        self.outcome='灯控未启动'
        self.unverified=False

    def run(self):
        bench=None
        try:
            if not self.port or course_port(list_ports.comports())!=self.port:
                raise RuntimeError('未匹配授权的飞控，或串口已变化')
            with serial.Serial(self.port,115200,timeout=.04,write_timeout=.5) as port:
                bench=MonitorBench(port,self)
                bench.demo(210)
            self.outcome='灯控与临时订阅已恢复' if bench.attempted else '已停止，未接管灯光'
        except Exception as exc:
            self.unverified=bool(bench and (bench.attempted and not bench.restored
                                           or bench.extra and not bench.stream_ok))
            reasons={'requires low throttle and RC':'请将油门收到底，并检查接收机',
                     'requires fresh standby heartbeat':'请核对飞控待机、上锁和心跳状态',
                     'unexpected firmware':'灯控仅支持 ArduCopter 3.6.7',
                     'unexpected starting state':'灯控或遥控订阅已占用，请检查设备设置',
                     'stale RC':'未收到新鲜遥控输入'}
            reason=reasons.get(str(exc),str(exc) or type(exc).__name__)
            if self.unverified:
                self.outcome='恢复未确认，请复核灯控参数和 SR0 订阅。'+reason
            else:
                self.outcome=('已恢复灯控。' if bench and bench.restored else '未启动灯控。')+reason
