"""Reusable bounded native U8 storage primitives; no libc or benchmark logic.
Registers supplied by caller must be distinct where documented. Scratch x9-x15.
All failure paths use the enclosing emitter's native-failure label.
"""
import direct

class ByteBuffer:
    def __init__(self,n,capacity):
        direct.need(isinstance(capacity,int) and 0<capacity<=1<<30,"native buffer capacity")
        self.n=n; self.capacity=capacity; self.slot=n.alloc()
        c=n.c
        for reg,value in enumerate((0,capacity,3,0x22,-1,0)):
            c.mov(reg,value)
        c.mov(8,222); c.emit(0xD4000001) # mmap
        c.emit(0xF100001F); c.branch("native-failure","cond",11)
        c.store(0,self.slot)

    def address(self,index):
        # x9 holds checked address; x10 scratch. Input register must not alias.
        direct.need(index not in (9,10,31),"buffer index register alias")
        c=self.n.c
        c.mov(10,self.capacity)
        c.emit(0xEB00001F|(10<<16)|(index<<5))
        c.branch("native-failure","cond",2) # unsigned >=, catches negative index
        c.load(9,self.slot)
        c.emit(0x8B000000|(index<<16)|(9<<5)|9)

    def get(self,dest,index):
        direct.need(0<=dest<31,"buffer destination register")
        self.address(index)
        self.n.c.emit(0x39400000|(9<<5)|dest)

    def put(self,index,value):
        direct.need(value not in (9,10,31),"buffer value register alias")
        c=self.n.c
        self.address(index)
        c.mov(10,255); c.emit(0xEB00001F|(10<<16)|(value<<5))
        c.branch("native-failure","cond",8)
        c.emit(0x39000000|(9<<5)|value)

    def release(self):
        c=self.n.c
        c.load(0,self.slot); c.mov(1,self.capacity)
        c.mov(8,215); c.emit(0xD4000001) # munmap
        c.branch("native-failure","nonzero",0)

def counted(n,count,index,body):
    """Emit runtime loop for 0..count-1. Body must preserve index.
    count is a bounded compile-time capacity, not an unrolled calculation.
    """
    direct.need(isinstance(count,int) and 0<=count<=direct.MAX_I,"native loop count")
    direct.need(19<=index<=28,"native loop index register")
    c=n.c; start=n.label()+"loop"; end=n.label()+"end"
    c.mov(index,0); c.mark(start)
    c.mov(10,count); c.emit(0xEB00001F|(10<<16)|(index<<5))
    c.branch(end,"cond",2)
    body(index)
    c.immediate(index,index,1); c.branch(start); c.mark(end)
