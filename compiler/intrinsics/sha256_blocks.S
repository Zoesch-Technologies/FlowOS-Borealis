// Scalar ARMv8-A SHA-256 compression for Flow's AArch64 compiler.
// Arguments (pushed in declared order on x28): h, msg, K, W, count.
// 1..256 complete 64-byte blocks; state and K/W are u32 word arrays.
// The message may be byte aligned. h/K/W must be naturally word-aligned
// and W is 256 bytes of nonoverlapping scratch, as in the Flow reference.
// No optional crypto/SIMD ISA, system instructions, stack spills or calls.
// Clobbers only x0-x17 and flags; consumes the five arguments from x28.
// The compiler emits these bytes inline, so there is deliberately no RET.
.arch armv8-a
.text
.global flow_sha256_blocks
flow_sha256_blocks:
    ldr x4, [x28], #8
    ldr x3, [x28], #8
    ldr x2, [x28], #8
    ldr x1, [x28], #8
    ldr x0, [x28], #8
    cbz x4, .Ldone
    cmp x4, #256
    b.hi .Ldone
.Lblock:
    mov x5, x3
    mov w6, #16
.Lread:
    // Big-endian message words; byte reads remain safe if unaligned.
    ldrb w7, [x1], #1
    ldrb w8, [x1], #1
    ldrb w9, [x1], #1
    ldrb w10, [x1], #1
    lsl w7, w7, #24
    orr w7, w7, w8, lsl #16
    orr w7, w7, w9, lsl #8
    orr w7, w7, w10
    str w7, [x5], #4
    subs w6, w6, #1
    b.ne .Lread
    mov w6, #48
.Lschedule:
    ldur w7, [x5, #-60] // W[i-15]
    ldur w8, [x5, #-8]  // W[i-2]
    ror w9, w7, #7
    eor w9, w9, w7, ror #18
    eor w9, w9, w7, lsr #3
    ror w10, w8, #17
    eor w10, w10, w8, ror #19
    eor w10, w10, w8, lsr #10
    ldur w7, [x5, #-64] // W[i-16]
    ldur w8, [x5, #-28] // W[i-7]
    add w9, w9, w10
    add w9, w9, w7
    add w9, w9, w8
    str w9, [x5], #4
    subs w6, w6, #1
    b.ne .Lschedule

    // a,b,c,d,e,f,g,h in w5..w12; x13/x14 walk K and W.
    ldr w5, [x0, #0]
    ldr w6, [x0, #4]
    ldr w7, [x0, #8]
    ldr w8, [x0, #12]
    ldr w9, [x0, #16]
    ldr w10, [x0, #20]
    ldr w11, [x0, #24]
    ldr w12, [x0, #28]
    mov x13, x2
    mov x14, x3
.Lround:
    // T1 = h + Sigma1(e) + Ch(e,f,g) + K[i] + W[i]
    ror w15, w9, #6
    eor w15, w15, w9, ror #11
    eor w15, w15, w9, ror #25
    eor w16, w10, w11
    and w16, w16, w9
    eor w16, w16, w11
    add w15, w15, w16
    add w15, w15, w12
    ldr w16, [x13], #4
    ldr w17, [x14], #4
    add w15, w15, w16
    add w15, w15, w17
    // T2 = Sigma0(a) + Maj(a,b,c)
    ror w16, w5, #2
    eor w16, w16, w5, ror #13
    eor w16, w16, w5, ror #22
    eor w17, w5, w6
    and w17, w17, w7
    and w12, w5, w6
    eor w17, w17, w12
    add w16, w16, w17
    // Rotate the state. W arithmetic reduces modulo 2^32.
    mov w12, w11
    mov w11, w10
    mov w10, w9
    add w9, w8, w15
    mov w8, w7
    mov w7, w6
    mov w6, w5
    add w5, w15, w16
    add x17, x3, #256
    cmp x14, x17
    b.ne .Lround
    ldr w13, [x0, #0]
    add w5, w5, w13
    str w5, [x0, #0]
    ldr w13, [x0, #4]
    add w6, w6, w13
    str w6, [x0, #4]
    ldr w13, [x0, #8]
    add w7, w7, w13
    str w7, [x0, #8]
    ldr w13, [x0, #12]
    add w8, w8, w13
    str w8, [x0, #12]
    ldr w13, [x0, #16]
    add w9, w9, w13
    str w9, [x0, #16]
    ldr w13, [x0, #20]
    add w10, w10, w13
    str w10, [x0, #20]
    ldr w13, [x0, #24]
    add w11, w11, w13
    str w11, [x0, #24]
    ldr w13, [x0, #28]
    add w12, w12, w13
    str w12, [x0, #28]
    subs x4, x4, #1
    b.ne .Lblock
.Ldone:
