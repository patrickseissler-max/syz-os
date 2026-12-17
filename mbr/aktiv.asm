; Minimaler MBR-Startcode: startet die aktive Partition (wie der Windows-MBR). Genau 440 Bytes, danach folgen
; Platten-Signatur und Partitionstabelle, die unveraendert bleiben.
bits 16
org 0x0600
start:
    cli
    xor ax, ax
    mov ss, ax
    mov sp, 0x7c00
    mov es, ax
    mov ds, ax
    sti
    mov si, 0x7c00
    mov di, 0x0600
    mov cx, 256
    cld
    rep movsw
    jmp 0x0000:go
go:
    mov [bootdrv], dl
    mov si, 0x0600 + 0x1be
    mov cx, 4
.suche:
    cmp byte [si], 0x80
    je .gefunden
    add si, 16
    loop .suche
    mov si, msg_keine
    jmp zeige
.gefunden:
    mov eax, [si + 8]
    mov [dap_lba], eax
    mov dl, [bootdrv]
    mov si, dap
    mov ah, 0x42
    int 0x13
    jc .fehler
    cmp word [0x7c00 + 510], 0xaa55
    jne .fehler
    mov dl, [bootdrv]
    jmp 0x0000:0x7c00
.fehler:
    mov si, msg_fehler
zeige:
    lodsb
    test al, al
    jz .halt
    mov ah, 0x0e
    mov bx, 7
    int 0x10
    jmp zeige
.halt:
    hlt
    jmp .halt
bootdrv db 0
dap:
    db 16, 0
    dw 1
    dw 0x7c00, 0
dap_lba:
    dd 0, 0
msg_keine db "Keine aktive Partition", 0
msg_fehler db "Startfehler", 0
times 440 - ($ - $$) db 0
