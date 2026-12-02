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

    def fill_constant(self,value):
        """Whole-buffer write: allocation proves every byte address valid."""
        direct.need(isinstance(value,int) and 0<=value<=255,"native byte fill")
        c=self.n.c
        c.load(19,self.slot);c.mov(20,self.capacity//8)
        c.mov(21,value*0x0101010101010101)
        top=self.n.label()+"fill";tail=self.n.label()+"tail"
        c.mark(top);c.branch(tail,"zero",20)
        c.emit(0xF8008400|(19<<5)|21) # STR X21,[X19],#8
        c.immediate(20,20,1,subtract=True);c.branch(top);c.mark(tail)
        for i in range(self.capacity%8):
            c.emit(0x39000000|(i<<10)|(19<<5)|21)

    def sum_bytes_wide(self):
        """64-byte unrolled reduction with four independent vector loads.
        Each horizontal sum fits 16 bits; scalar accumulation is exact.
        Full groups only, then full 16-byte vectors and scalar tail."""
        c=self.n.c
        c.load(19,self.slot);c.mov(20,self.capacity//64);c.mov(21,0)
        c.mov(23,0);c.mov(24,0);c.mov(25,0)
        top=self.n.label()+"wide";tail=self.n.label()+"widetail"
        c.branch(tail,"zero",20);c.mark(top)
        for v in range(4):
            c.emit(0x3CC10660|v) # LDR Qv,[X19],#16
        for v in range(4):
            c.emit(0x6E303800|(v<<5)|(v+4)) # UADDLV H(v+4),Vv.16B
        for v,acc in enumerate((21,23,24,25)):
            c.emit(0x0E023C00|((v+4)<<5)|22) # UMOV W22,V(v+4).H[0]
            c.emit(0x8B000000|(22<<16)|(acc<<5)|acc)
        c.emit(0xF1000694);c.branch(top,"cond",1)
        c.mark(tail)
        for acc in (23,24,25):
            c.emit(0x8B000000|(acc<<16)|(21<<5)|21)
        for _ in range((self.capacity%64)//16):
            c.emit(0x3CC10660)
            c.emit(0x6E303801)
            c.emit(0x0E023C36)
            c.emit(0x8B1602B5)
        for i in range(self.capacity%16):
            c.emit(0x39400000|(i<<10)|(19<<5)|22)
            c.emit(0x8B1602B5)
        return 21

    def fill_wide(self,value):
        """64-byte fill groups, with exact vector and scalar tails."""
        direct.need(isinstance(value,int) and 0<=value<=255,"native byte fill")
        c=self.n.c
        c.load(19,self.slot);c.mov(20,self.capacity//64);c.mov(21,value)
        c.emit(0x4E010EA0)
        top=self.n.label()+"widefill";tail=self.n.label()+"widefilltail"
        c.branch(tail,"zero",20);c.mark(top)
        for _ in range(4):c.emit(0x3C810660)
        c.emit(0xF1000694);c.branch(top,"cond",1)
        c.mark(tail)
        for _ in range((self.capacity%64)//16):c.emit(0x3C810660)
        for i in range(self.capacity%16):
            c.emit(0x39000000|(i<<10)|(19<<5)|21)

    def sum_bytes_vector(self):
        """NEON UADDLV over 16 unsigned bytes; each block fits uint16.
        Accumulate into uint64 (capacity * 255 <= 2**38).
        No overread: full vectors plus scalar tail."""
        c=self.n.c
        c.load(19,self.slot);c.mov(20,self.capacity//16);c.mov(21,0)
        top=self.n.label()+"vsum";tail=self.n.label()+"vtail"
        c.branch(tail,"zero",20);c.mark(top)
        c.emit(0x3CC10660) # LDR Q0,[X19],#16
        c.emit(0x6E303801) # UADDLV H1,V0.16B
        c.emit(0x0E023C36) # UMOV W22,V1.H[0]
        c.emit(0x8B1602B5) # ADD X21,X21,X22
        c.emit(0xF1000694) # SUBS X20,X20,#1
        c.branch(top,"cond",1)
        c.mark(tail)
        for i in range(self.capacity%16):
            c.emit(0x39400000|(i<<10)|(19<<5)|22)
            c.emit(0x8B1602B5)
        return 21

    def fill_vector(self,value):
        """Fill complete 16-byte vectors, with byte-exact tail."""
        direct.need(isinstance(value,int) and 0<=value<=255,"native byte fill")
        c=self.n.c
        c.load(19,self.slot);c.mov(20,self.capacity//16);c.mov(21,value)
        c.emit(0x4E010EA0) # DUP V0.16B,W21
        top=self.n.label()+"vfill";tail=self.n.label()+"vfilltail"
        c.branch(tail,"zero",20);c.mark(top)
        c.emit(0x3C810660) # STR Q0,[X19],#16
        c.emit(0xF1000694) # SUBS X20,X20,#1
        c.branch(top,"cond",1);c.mark(tail)
        for i in range(self.capacity%16):
            c.emit(0x39000000|(i<<10)|(19<<5)|21)

    def sum_bytes(self):
        """Exact byte sum with an allocation-bounded pointer loop."""
        c=self.n.c
        c.load(19,self.slot);c.mov(20,self.capacity);c.mov(21,0)
        top=self.n.label()+"sum";end=self.n.label()+"sumend"
        c.mark(top);c.branch(end,"zero",20)
        c.emit(0x38401400|(19<<5)|22) # LDRB W22,[X19],#1
        c.emit(0x8B000000|(22<<16)|(21<<5)|21)
        c.immediate(20,20,1,subtract=True);c.branch(top);c.mark(end)
        return 21

    def write_range_constant(self,lo,hi,step,value,tight=False):
        """Inclusive increasing range. Check endpoints once, then keep
        induction, limit, stride, base and replacement in registers."""
        c=self.n.c
        direct.need(0<=value<=255,"native byte replacement")
        c.load(19,lo.slot);c.load(20,hi.slot);c.load(21,step.slot)
        c.emit(0xF100001F|(21<<5));c.branch("native-failure","cond",13)
        done=self.n.label()+"writeend";top=self.n.label()+"write"
        c.emit(0xEB00001F|(20<<16)|(19<<5));c.branch(done,"cond",12)
        c.emit(0xF100001F|(19<<5));c.branch("native-failure","cond",11)
        # Upper endpoint may be beyond capacity even if the last visited
        # element is valid. In that case retain a check on each visited index.
        c.mov(24,self.capacity);c.load(22,self.slot);c.mov(23,value)
        checked=self.n.label()+"checked"
        c.emit(0xEB00001F|(24<<16)|(20<<5));c.branch(checked,"cond",2)
        if tight:
            # Here 0 <= lo <= hi < capacity <= 2**30 and stride > 0.
            # A stride larger than hi-lo gives exactly one write; otherwise
            # every increment is <= 2**31, proving signed overflow impossible.
            c.emit(0xCB000000|(19<<16)|(20<<5)|25) # remaining span
            c.emit(0xEB00001F|(25<<16)|(21<<5))
            many=self.n.label()+"many"
            c.branch(many,"cond",9) # unsigned <=
            c.emit(0x38206800|(19<<16)|(22<<5)|23)
            c.branch(done)
            c.mark(many)
            c.mark(top)
            c.emit(0x38206800|(19<<16)|(22<<5)|23)
            c.emit(0x8B000000|(21<<16)|(19<<5)|19)
            c.emit(0xEB00001F|(20<<16)|(19<<5));c.branch(top,"cond",13)
            c.branch(done)
        else:
            c.mark(top)
            c.emit(0x38206800|(19<<16)|(22<<5)|23)
            c.emit(0xAB000000|(21<<16)|(19<<5)|19);c.branch(done,"cond",6)
            c.emit(0xEB00001F|(20<<16)|(19<<5));c.branch(top,"cond",13)
            c.branch(done)
        c.mark(checked)
        c.emit(0xEB00001F|(24<<16)|(19<<5));c.branch("native-failure","cond",2)
        c.emit(0x38206800|(19<<16)|(22<<5)|23)
        c.emit(0xAB000000|(21<<16)|(19<<5)|19);c.branch(done,"cond",6)
        c.emit(0xEB00001F|(20<<16)|(19<<5));c.branch(checked,"cond",13)
        c.mark(done)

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
