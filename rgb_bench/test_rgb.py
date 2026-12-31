"""仅在内存中生成和解码报文。"""
import unittest
import io
from unittest.mock import patch
from rgb_test import Switch, pulse_train, Bench, mav, LED, RC
from types import SimpleNamespace


class BenchTests(unittest.TestCase):
    def test_switch(self):
        s=Switch()
        self.assertEqual([s.update(100,999) for _ in range(6)],[None]*6)
        cases=[(200,999),(300,999),(400,999),(500,1499),(600,1499),(700,1300),
               (800,1499),(900,1499),(1000,1499),(1100,1999),(1600,1999),
               (1700,1999),(1800,1999),(1900,999),(2000,999),(2100,999)]
        self.assertEqual(list(filter(None,[s.update(t,v) for t,v in cases])),['blue','green','red','blue'])

    def test_rgb(self):
        for i,c in enumerate(('blue','green','red'),1):
            f=io.BytesIO()
            app=Bench(f,io.StringIO())
            with patch('builtins.print'):
                for t,name in pulse_train(c,0):
                    app.color(name)
            messages=mav.MAVLink(None).parse_buffer(f.getvalue())
            rgb=[0,0,0]
            rgb[3-i]=255
            self.assertEqual([list(m.custom_bytes[:3]) for m in messages],[rgb,[0,0,0]]*i)
            self.assertTrue(all(m.get_type()=='LED_CONTROL' and m.custom_len==3 for m in messages))

    def test_restore_on_error(self):
        class Fake(Bench):
            def check(self):pass
            def wait(self,*args,**kwargs):return SimpleNamespace(flight_sw_version=0x30607ff)
            def get(self,name):return SimpleNamespace(param_type=2,param_value=0)
            def override(self,n):events.append((LED,n))
            def stream(self,on):events.append((RC,on))
            def read(self):return SimpleNamespace(get_type=lambda:'RC_CHANNELS',chancount=16,chan3_raw=1066,chan5_raw=999,time_boot_ms=next(stamps))
            def color(self,name):raise ValueError('test interrupted')
        stamps=iter([1,101,201])
        events=[]
        with patch('builtins.print'),self.assertRaisesRegex(ValueError,'interrupted'):
            Fake(io.BytesIO(),io.StringIO()).demo(10)
        self.assertEqual(events,[(RC,True),(LED,1),(LED,0),(RC,False)])


if __name__=='__main__':
    unittest.main()
