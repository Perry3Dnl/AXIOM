"""Execute the actual native phone UI and solver as ARM64; no substitute physics."""
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine,backend,BASE,UC_HOOK_CODE
class PhoneSmoke(unittest.TestCase):
    def test_phone_scene(self):
        backend.set_frame(512,896)
        backend.TOUCH_EVENTS=True
        backend.BUFFER_WORDS=400000
        try:
            src=(ROOT/"core/physics/water/native.axc").read_text()+"\n"+(ROOT/"ui/apps/water-native/phone.axc").read_text()
            m=Machine(src)
            m.uc.hook_del(m.code_hook)
            m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
            m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
            def call(name,*a):
                value=m.call("axiom:"+name,*a,limit=1_000_000_000)
                self.assertFalse(m.fault,name)
                return value
            call("ui_init")
            self.assertEqual(call("wnN"),400)
            self.assertEqual(call("hd",8),248)
            self.assertLessEqual(call("wnWords"),backend.BUFFER_WORDS)
            call("ui_frame")
            self.assertEqual(call("hd",12),1)
            self.assertEqual(call("hd",13),0)
            # Push one actual fluid packet through the touch interface.
            i=call("wnN")-9
            x=call("screen_x",i); y=call("screen_y",i)
            call("ui_touch",x,y,0)
            self.assertEqual(call("ld",4+1,i),(1<<64)-1024)
            self.assertEqual(call("ld",7,i),0)
            call("ui_frame")
            self.assertEqual(call("hd",12),2)
            self.assertEqual(call("hd",13),0)
            call("ui_touch",410,20,0)
            self.assertEqual(call("hd",12),0)
            self.assertEqual(call("hd",8),248)
        finally:
            backend.set_frame(160,128)
            backend.TOUCH_EVENTS=False
            backend.BUFFER_WORDS=0
if __name__=="__main__":
    unittest.main(verbosity=2)
