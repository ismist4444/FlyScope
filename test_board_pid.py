"""全程在内存模拟飞控，不打开串口。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from board_pid import Session,fmt,real32,mav,mapping,snapshot,load_file,write_file,recovery
from main import Window,QApplication,QMessageBox
from PySide6.QtCore import Qt


class Wire:
    port='SIM'
    in_waiting=4096
    def __init__(self,ap=12):
        self.ap=ap
        self.source=mav.MAVLink(None,srcSystem=2,srcComponent=1)
        self.formats={key:real32(.15) for key,_,_ in mapping('PX4' if ap==12 else 'ArduPilot')}
        self.inbox=[]
        self.writes=[]
        self.armed=False
        self.failure=''
        self.uid=1234567
        self.version=0x01070300 if ap==12 else 0x030607ff

    def __enter__(self):
        return self

    def __exit__(self,*args):
        pass

    def read(self,n):
        if self.inbox:
            return self.inbox.pop(0)
        return mav.MAVLink_heartbeat_message(2,self.ap,128 if self.armed else 81,0,3,3).pack(self.source)

    def write(self,buf):
        msg=mav.MAVLink(None).parse_char(buf)
        assert (msg.target_system,msg.target_component)==(2,1)
        k=msg.get_type()
        if k=='COMMAND_LONG':
            assert msg.command==520
            out=mav.MAVLink_autopilot_version_message(0,self.version,0,0,0,*([[0]*8]*3),0,0,self.uid)
        else:
            name=msg.param_id
            assert name in self.formats
            if k=='PARAM_SET':
                assert msg.param_type==9
                self.writes.append((name,msg.param_value))
                if self.failure!='reject':
                    self.formats[name]=msg.param_value
            else:
                assert k=='PARAM_REQUEST_READ'
            value=self.formats[name]
            if self.failure=='readback' and self.writes and k=='PARAM_REQUEST_READ':
                value=0
            out=mav.MAVLink_param_value_message(name.encode(),value,9,12,0)
        self.inbox.append(out.pack(self.source))
        return len(buf)


def base(wire):
    s=Session(wire)
    return snapshot(s.identify(),s.read_all())


class Protocol(unittest.TestCase):
    def test_restore_multiple_restart_interruption(self):
        for ap in (12,3):
            with TemporaryDirectory() as d:
                w=Wire(ap)
                initial=base(w)
                a,b,*_=w.formats
                for key,v in [(a,.2),(b,.4),(a,.3)]:
                    s=Session(w)
                    s.identify()
                    s.apply(base(w),key,v,d)
                current=base(w)
                path,diff=recovery(d,current)
                self.assertEqual(load_file(path)['values'],initial['values'])
                self.assertEqual(set(diff),{a,b})
                r=Session(w)
                r.identify()
                original=r.apply
                def interrupt(*args,**kwargs):
                    if len(w.writes)==4:
                        raise OSError('disconnect')
                    return original(*args,**kwargs)
                with patch.object(r,'apply',side_effect=interrupt),self.assertRaises(OSError):
                    r.restore(current,diff,d)
                current=base(w)
                _,remaining=recovery(d,current)
                self.assertEqual(set(remaining),{b})
                r=Session(w)
                r.identify()
                self.assertEqual(r.restore(current,remaining,d),initial['values'])
                self.assertEqual(len(w.writes),5)
                self.assertEqual(recovery(d,base(w)),(None,{}))

    def test_restore_conflict_wrong_board_and_corruption(self):
        with TemporaryDirectory() as d:
            w=Wire()
            s=Session(w)
            s.identify()
            s.apply(base(w),'MC_ROLL_P',.2,d)
            current=base(w)
            path,diff=recovery(d,current)
            w.uid+=1
            r=Session(w)
            r.identify()
            self.assertRaises(ValueError,r.restore,current,diff,d)
            w.uid-=1
            w.formats['MC_PITCH_P']=1
            self.assertRaises(RuntimeError,recovery,d,base(w))
            path.write_text('{}')
            self.assertRaises(ValueError,recovery,d,current)
            self.assertEqual(len(w.writes),1)

    def test_read_edit_verify_restore_both(self):
        for ap,key in [(12,'MC_ROLLRATE_P'),(3,'ATC_RAT_RLL_P')]:
            wire=Wire(ap)
            b=base(wire)
            self.assertEqual(len(b['values']),12)
            self.assertEqual(wire.writes,[])
            with TemporaryDirectory() as d:
                s=Session(wire)
                s.identify()
                out=s.apply(b,key,.149,d)
                self.assertEqual(wire.writes,[(key,real32(.149))])
                self.assertEqual(fmt(out[key]),'0.149')
                saved=load_file(s.backup)
                self.assertEqual(saved['values'],b['values'])
                current=base(wire)
                r=Session(wire)
                r.identify()
                self.assertEqual(r.apply(current,key,saved['values'][key],d),b['values'])
                self.assertEqual(len(wire.writes),2)

    def test_no_send_on_mismatch(self):
        for reason in ['uid','version','armed','unknown','conflict','disarm_lost','backup','zero']:
            wire=Wire()
            b=base(wire)
            if reason=='uid': wire.uid+=1
            if reason=='version': wire.version+=1
            if reason=='armed': wire.armed=True
            if reason=='conflict': wire.formats['MC_PITCH_P']=1
            s=Session(wire)
            s.identify()
            if reason=='disarm_lost': wire.armed=True
            with TemporaryDirectory() as d:
                if reason=='backup':
                    d=Path(d)/'occupied'
                    d.touch()
                with self.assertRaises((OSError,ValueError)):
                    s.apply(b,'SYS_AUTOSTART' if reason=='unknown' else 'MC_ROLL_P',0 if reason=='zero' else 5,d)
            self.assertFalse(wire.writes)

    def test_bad_echo_or_readback_is_not_retried(self):
        for reason in ('reject','readback'):
            wire=Wire()
            b=base(wire)
            s=Session(wire)
            s.identify()
            wire.failure=reason
            with TemporaryDirectory() as d:
                with self.assertRaises(ValueError):
                    s.apply(b,'MC_ROLL_P',1,d)
                self.assertTrue(s.backup.is_file())
                self.assertEqual(len(wire.writes),1)

    def test_bad_file_and_numbers(self):
        for v in (-1,True,'NaN',float('nan'),float('inf'),1e-50):
            with self.assertRaises(ValueError): real32(v)
        with TemporaryDirectory() as d:
            path=Path(d)/'bad.json'
            b=base(Wire())
            b['values']['ATC_RAT_RLL_P']=1
            write_file(path,b)
            self.assertRaises(ValueError,load_file,path)
            self.assertRaises(FileExistsError,write_file,path,b)


class WindowTest(unittest.TestCase):
    def test_ui_import_is_staged_only(self):
        app=QApplication.instance() or QApplication([])
        wire=Wire()
        with patch('main.list_ports.comports',return_value=[]),patch('board_pid_page.serial.Serial',return_value=wire),TemporaryDirectory() as d,patch('board_pid_page.folder',return_value=Path(d)):
            w=Window()
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.ports.addItem('测试','SIM')
            w.ports.setCurrentIndex(0)
            w.show()
            q=w.board_pid
            w.tabs.setCurrentWidget(q)
            q.read.click()
            self.assertFalse(w.connect_btn.isEnabled())
            self.assertTrue(q.job.wait(4000))
            app.processEvents()
            self.assertTrue(w.connect_btn.isEnabled())
            self.assertEqual(q.table.rowCount(),12)
            self.assertIsNotNone(q.data)
            q.table.setCurrentCell(1,0)
            q.edit('0.149')
            self.assertTrue(q.apply_btn.isEnabled())
            with patch.object(QMessageBox,'warning',return_value=QMessageBox.No):
                q.apply_btn.click()
            self.assertFalse(wire.writes)
            with patch.object(QMessageBox,'warning',return_value=QMessageBox.Yes):
                q.apply_btn.click()
                self.assertTrue(q.job.wait(4000))
                app.processEvents()
            self.assertEqual(wire.writes,[('MC_ROLLRATE_P',real32(.149))])
            q.preview(load_file(next(Path(d).glob('*.json'))))
            self.assertTrue(q.apply_btn.isEnabled())
            self.assertEqual(len(wire.writes),1)
            self.assertRaises(ValueError,q.preview,base(Wire(3)))
            self.assertTrue(q.restore_btn.isEnabled())
            with patch.object(QMessageBox,'warning',return_value=QMessageBox.No):
                q.restore_btn.click()
            self.assertEqual(len(wire.writes),1)
            with patch.object(QMessageBox,'warning',return_value=QMessageBox.Yes):
                q.restore_btn.click()
                self.assertTrue(q.job.wait(4000))
                app.processEvents()
            self.assertFalse(q.restore_btn.isEnabled())
            self.assertFalse(q.unresolved)
            self.assertEqual(wire.writes[-1],('MC_ROLLRATE_P',real32(.15)))
            w.close()
