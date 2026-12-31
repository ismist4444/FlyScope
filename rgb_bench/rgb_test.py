"""独立 ArduCopter 3.6.7 USB 台架实验。仅可写 NTF_LED_OVERRIDE，正常退出时恢复。"""
import argparse
import collections
import os
from datetime import datetime
from pathlib import Path
from time import monotonic
import serial
from serial.tools.list_ports import comports
from pymavlink.dialects.v20 import ardupilotmega as mav

LED = 'NTF_LED_OVERRIDE'
RC = 'SR0_RC_CHAN'
COLORS = {'blue':(0,0,255), 'green':(0,255,0), 'red':(255,0,0), 'off':(0,0,0)}
PULSES = {'blue':1,'green':2,'red':3}


def course_port(ports):
    """仅匹配显式配置且唯一的 USB 设备。禁止使用空值或全零占位序列号。"""
    serial_number = os.getenv('FLYSCOPE_RGB_SERIAL', '').strip()
    if not serial_number.strip('0'):
        return None
    matches = [p.device for p in ports
               if (p.vid, p.pid) == (0x0483, 0x5740)
               and getattr(p, 'serial_number', None) == serial_number]
    return matches[0] if len(matches) == 1 else None


def pulse_train(name,start):
    for i in range(PULSES[name]):
        yield start+i*1.25,name
        yield start+i*1.25+.85,'off'


class Switch:
    def __init__(self):
        self.history = collections.deque(maxlen=3)
        self.previous = None

    def update(self, stamp, us):
        if self.history:
            diff = stamp-self.history[-1][0]
            if diff == 0:
                return
            if diff < 0 or diff > 300:
                self.history.clear()
                self.previous = None
        color = next((c for center,c in [(1000,'blue'),(1500,'green'),(2000,'red')]
                      if abs(us-center)<=100),None)
        self.history.append((stamp,color))
        if color and color != self.previous and len(self.history)==3 and all(c==color for _,c in self.history):
            self.previous=color
            return color


class Bench:
    def __init__(self, port, log):
        self.m = mav.MAVLink(port,srcSystem=255,srcComponent=190)
        self.m.robust_parsing = True
        self.log = log
        self.hb = 0
        self.ready = False

    def note(self,*args):
        print(*args,flush=True)
        print(datetime.now().isoformat(timespec='milliseconds'),*args,file=self.log,flush=True)

    def read(self):
        v=self.m.parse_char(self.m.file.read(1))
        if v is None or (v.get_srcSystem(),v.get_srcComponent())!=(1,1):
            return None
        if v.get_type()=='HEARTBEAT':
            self.hb=monotonic()
            self.ready=(v.autopilot==3 and v.system_status==3 and not v.base_mode & 160)
        return v

    def wait(self, kind, name=None, seconds=2):
        end=monotonic()+seconds
        while monotonic()<end:
            v=self.read()
            if v and v.get_type()==kind and (not name or v.param_id==name):
                return v
        raise TimeoutError(name or kind)

    def get(self,name):
        self.m.param_request_read_send(1,1,name.encode(),-1,force_mavlink1=True)
        return self.wait('PARAM_VALUE',name)

    def check(self):
        if not self.ready or monotonic()-self.hb>3:
            raise RuntimeError('requires fresh standby heartbeat')

    def override(self,value):
        if value not in (0,1):
            raise ValueError(value)
        if value:
            self.check()
        self.m.param_set_send(1,1,LED.encode(),float(value),self.param_type,force_mavlink1=True)
        ack=self.wait('PARAM_VALUE',LED)
        readback=self.get(LED)
        self.note(LED,ack.param_value,'readback',readback.param_value)
        if readback.param_value!=value:
            raise RuntimeError('LED setting mismatch')

    def color(self,name):
        rgb=COLORS[name]
        self.m.led_control_send(1,1,0,255,3,list(rgb)+[0]*21,force_mavlink1=True)
        self.note('LED_CONTROL',name,rgb)

    def stream(self,on):
        self.m.request_data_stream_send(1,1,3,10 if on else 0,int(on),force_mavlink1=True)

    def stopping(self):
        return False

    def demo(self,seconds):
        self.wait('HEARTBEAT',seconds=4)
        self.check()
        self.m.autopilot_version_request_send(1,1,force_mavlink1=True)
        version=self.wait('AUTOPILOT_VERSION')
        if version.flight_sw_version != 0x30607ff:
            raise RuntimeError('unexpected firmware')
        original=self.get(LED)
        self.param_type=original.param_type
        rate=self.get(RC).param_value
        self.note('before',LED,original.param_value,RC,rate)
        if original.param_value!=0 or rate!=0:
            raise RuntimeError('unexpected starting state')
        changed=False
        try:
            self.stream(True)
            switch=Switch()
            start=last=monotonic()
            queue=collections.deque()
            sequence=[]
            restore_at=None
            while monotonic()-start<seconds and not self.stopping():
                v=self.read()
                now=monotonic()
                self.check()
                if now-last>1.5:
                    raise RuntimeError('stale RC')
                if v and v.get_type()=='RC_CHANNELS':
                    last=now
                    if v.chancount<5 or not 900<=v.chan3_raw<=1150:
                        raise RuntimeError('requires low throttle and RC')
                    name=switch.update(v.time_boot_ms,v.chan5_raw)
                    if name:
                        restore_at=None
                        if not changed:
                            changed=True
                            self.override(1)
                        self.note('CH5',v.chan5_raw,name)
                        sequence.append(name)
                        queue.clear()
                        now=monotonic()
                        queue.extend(pulse_train(name,now))
                if self.stopping():
                    break
                if queue and now>=queue[0][0]:
                    self.color(queue.popleft()[1])
                if not queue and set(sequence)>=set(PULSES) and sequence[-1]=='blue':
                    if restore_at is None:
                        restore_at=monotonic()+8
                        self.note('Final blue finished. Dark for 8 seconds, then normal ArduPilot status LED.')
                    if now>=restore_at:
                        break
            self.note('sequence',sequence)
        finally:
            try:
                if changed:
                    for attempt in range(3):
                        try:
                            self.override(0)
                            break
                        except (TimeoutError, RuntimeError):
                            if attempt==2: raise
            finally:
                self.stream(False)
                restored,rate=self.get(LED).param_value,self.get(RC).param_value
                self.note('after', LED,restored,RC,rate)
                if restored!=0 or rate!=0:
                    raise RuntimeError('restore check failed')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ch5',action='store_true',required=True)
    p.add_argument('--seconds',type=int,default=150)
    args=p.parse_args()
    if not 10<=args.seconds<=240:p.error('10..240 seconds')
    device=course_port(comports())
    if not device:
        p.error('No unique board matching FLYSCOPE_RGB_SERIAL and USB 0483:5740.')
    path=Path(__file__).parent/datetime.now().strftime('rgb_%Y%m%d_%H%M%S.txt')
    with serial.Serial(device,115200,timeout=.04,write_timeout=.5) as s, path.open('x',encoding='utf8') as f:
        Bench(s,f).demo(args.seconds)
