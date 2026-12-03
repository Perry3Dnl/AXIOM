"""Execute the AXIOM encoder, compare it against the existing A64 emitter.
Unicorn is a verification harness, not a component of the generated app.
"""
import random
import struct
import unittest
from test_direct import Machine, ROOT
import direct as backend

class EncoderTests(unittest.TestCase):
    def test_instruction_words_and_bytes(self):
        m=Machine((ROOT/"core/native/selfhost/encoder.axc").read_text())
        def check(name,args,expected):
            actual=m.call("axiom:"+name,*args)
            self.assertFalse(m.fault,(name,args))
            self.assertEqual(actual,expected,(name,args))
            raw=bytes(m.call("axiom:byte_at",actual,i) for i in range(4))
            self.assertEqual(raw,struct.pack("<I",expected))
        rng=random.Random(610)
        for k in range(100):
            rd,rn,rm=[rng.randrange(32) for _ in range(3)]
            imm=rng.randrange(65536); half=rng.randrange(4)
            off=rng.randrange(4096)*8; small=rng.randrange(4096)
            c=backend.A64(); c.mov(rd,imm)
            check("movz",(rd,imm),c.words[0])
            c=backend.A64(); c.mov(rd,imm<<16*half)
            check("movk",(rd,imm,half),0xf2800000|(half<<21)|(imm<<5)|rd)
            for name,sub in (("add_imm",False),("sub_imm",True)):
                c=backend.A64(); c.imm(rd,rn,small,sub)
                check(name,(rd,rn,small),c.words[0])
            for name,store in (("ldr64",False),("str64",True)):
                c=backend.A64(); (c.st if store else c.ld)(rd,rn,off)
                check(name,(rd,rn,off),c.words[0])
            for name,op in (("add_reg","add"),("sub_reg","sub"),("mul_reg","mul")):
                c=backend.A64(); c.op(op,rd,rn,rm)
                check(name,(rd,rn,rm),c.words[0])
        for delta in (-33554432,-1,0,1,33554431):
            for name,kind in (("branch","b"),("branch_link","bl")):
                c=backend.A64(); c.branch("target",kind)
                c.labels["target"]=backend.TEXT+delta*4
                check(name,(delta,),struct.unpack_from("<I",c.finish())[0])
        for delta in (-262144,-1,0,1,262143):
            for name,kind,arg in (("branch_cond","cond",13),("cbz","zero",31),("cbnz","nonzero",0)):
                c=backend.A64(); c.branch("target",kind,arg)
                c.labels["target"]=backend.TEXT+delta*4
                check(name,(delta,arg),struct.unpack_from("<I",c.finish())[0])
        for delta in (-1048576,-5,-4,-1,0,1,4,5,1048575):
            c=backend.A64(); c.adr(7,"target")
            c.labels["target"]=backend.TEXT+delta
            check("adr_word",(7,delta),struct.unpack_from("<I",c.finish())[0])
        check("ret_word",(),0xd65f03c0)

if __name__=="__main__":
    unittest.main()
