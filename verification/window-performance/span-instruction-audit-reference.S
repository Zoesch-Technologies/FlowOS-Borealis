.text
.global fill_begin
fill_begin:
 ldr x2,[x28],#8
 ldr x1,[x28],#8
 ldr x0,[x28],#8
 cmp x1,#0
 b.le fill_done
 cmp x1,#4096
 b.gt fill_done
 tst x0,#3
 b.ne fill_done
 uxtw x2,w2
 orr x2,x2,x2,lsl #32
 tbz x0,#2,fill_bulk
 str w2,[x0],#4
 sub x1,x1,#1
fill_bulk:
 cmp x1,#16
 b.lt fill_pair
 str x2,[x0,#0]
 str x2,[x0,#8]
 str x2,[x0,#16]
 str x2,[x0,#24]
 str x2,[x0,#32]
 str x2,[x0,#40]
 str x2,[x0,#48]
 str x2,[x0,#56]
 add x0,x0,#64
 sub x1,x1,#16
 b fill_bulk
fill_pair:
 cmp x1,#2
 b.lt fill_tail
 str x2,[x0],#8
 sub x1,x1,#2
 b fill_pair
fill_tail:
 cbz x1,fill_done
 str w2,[x0]
fill_done:
.global copy_begin
copy_begin:
 ldr x2,[x28],#8
 ldr x1,[x28],#8
 ldr x0,[x28],#8
 cmp x2,#0
 b.le copy_done
 cmp x2,#4096
 b.gt copy_done
 orr x3,x0,x1
 tst x3,#3
 b.ne copy_done
 eor x3,x0,x1
 tbnz x3,#2,copy_pixel
 tbz x0,#2,copy_bulk
 ldr w3,[x0],#4
 str w3,[x1],#4
 sub x2,x2,#1
copy_bulk:
 cmp x2,#8
 b.lt copy_pair
 ldr x3,[x0,#0]
 str x3,[x1,#0]
 ldr x3,[x0,#8]
 str x3,[x1,#8]
 ldr x3,[x0,#16]
 str x3,[x1,#16]
 ldr x3,[x0,#24]
 str x3,[x1,#24]
 add x0,x0,#32
 add x1,x1,#32
 sub x2,x2,#8
 b copy_bulk
copy_pair:
 cmp x2,#2
 b.lt copy_pixel
 ldr x3,[x0],#8
 str x3,[x1],#8
 sub x2,x2,#2
 b copy_pair
copy_pixel:
 cbz x2,copy_done
 ldr w3,[x0],#4
 str w3,[x1],#4
 subs x2,x2,#1
 b.ne copy_pixel
copy_done:
.global convert_begin
convert_begin:
 ldr x3,[x28],#8
 ldr x2,[x28],#8
 ldr x1,[x28],#8
 ldr x0,[x28],#8
 cmp x2,#0
 b.le convert_done
 cmp x2,#4096
 b.gt convert_done
 orr x4,x0,x1
 tst x4,#3
 b.ne convert_done
 cmp x3,#1
 b.ne convert_bgr
convert_rgb_loop:
 ldr w4,[x0],#4
 and w5,w4,#0xff
 lsl w5,w5,#16
 ubfx w6,w4,#16,#8
 and w4,w4,#0xff00
 orr w4,w4,w5
 orr w4,w4,w6
 orr w4,w4,#0xff000000
 str w4,[x1],#4
 subs x2,x2,#1
 b.ne convert_rgb_loop
 b convert_done
convert_bgr:
 ldr w4,[x0],#4
 orr w4,w4,#0xff000000
 str w4,[x1],#4
 subs x2,x2,#1
 b.ne convert_bgr
convert_done:
.global blend_begin
blend_begin:
 ldr x3,[x28],#8
 ldr x2,[x28],#8
 ldr x1,[x28],#8
 ldr x0,[x28],#8
 cmp x1,#0
 b.le blend_done
 cmp x1,#4096
 b.gt blend_done
 tst x0,#3
 b.ne blend_done
 cmp x3,#0
 b.le blend_done
 cmp x3,#255
 b.gt blend_done
 mov w4,#255
 sub w4,w4,w3
 ubfx w5,w2,#16,#8
 ubfx w6,w2,#8,#8
 and w7,w2,#255
 mul w5,w5,w3
 mul w6,w6,w3
 mul w7,w7,w3
 add w5,w5,#128
 add w6,w6,#128
 add w7,w7,#128
blend_loop:
 ldr w2,[x0]
 ubfx w8,w2,#16,#8
 ubfx w9,w2,#8,#8
 and w10,w2,#255
 madd w8,w8,w4,w5
 madd w9,w9,w4,w6
 madd w10,w10,w4,w7
 lsr w8,w8,#8
 lsr w9,w9,#8
 lsr w10,w10,#8
 orr w10,w10,w8,lsl #16
 orr w10,w10,w9,lsl #8
 str w10,[x0],#4
 subs x1,x1,#1
 b.ne blend_loop
blend_done:
