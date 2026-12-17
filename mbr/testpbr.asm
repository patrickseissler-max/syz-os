bits 16
org 0x7c00
    mov si, text
.l: lodsb
    test al, al
    jz .h
    mov dx, 0x3f8
    out dx, al
    jmp .l
.h: hlt
    jmp .h
text db "WINDOWS-OK", 10, 0
times 510 - ($ - $$) db 0
dw 0xaa55
