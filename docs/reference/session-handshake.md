# DirectPlay 8 session handshake — captured reference (2026-12-11, decoded 2026-12-18)

Ground truth captured on the loopback interface (`captures/hd2_v4_loopback.pcapng`)
between the ORIGINAL HD2 client and ORIGINAL dedicated server in `domain local`
(LAN) mode, IPv6 disabled (session runs over IPv4).

## IMPORTANT: which socket pair is the handshake on

The DirectPlay host handshake is on **2302 (client) <-> 31567 (server)** — the SAME
socket pair that performed enumeration. It COMPLETES (CONNECT → CONNECTED →
0xC1 → 0xC2 → 0xC3) and then continues with periodic KeepAlive/SACK exchange.

The 12-byte frames on `60207 -> 31568` (`40 ff fe cc 05 bc e8 f2 fa bc 28 00`) and
the ~501-byte server replies there are a SEPARATE HD2 transport (not the DirectPlay
Reliable handshake) and remain undecoded.

## Enumeration (before the session connect)

Query (broadcast 255.255.255.255:31567 from 2302):
```
000221620182b0e52aa0cfd4119e1d0050fc213de600000000
```
Response (server 31567 -> 2302), 129 bytes:
```
000321626a00000010000000500000000100000000000000010000005800000012000000
000000000000000000000000000000000000000000000000002e651a3b4e3ab74c913b22
3361b08f4682b0e52aa0cfd4119e1d0050fc213de67400650073007400670061006d006500
00000499c9a58d85c5003004200878da1300
```
- application GUID = {2AE5B082-CFA0-11D4-9E1D-0050FC213DE6}
- session name = "testgame" (UTF-16-LE)

## Reliable handshake (2302 <-> 31567), frames 179-188

All multi-byte values little-endian.

### CONNECT (client -> server), frame 179 — 16 bytes
```
88 01 00 00 06 00 01 00 58 c1 84 d1 dd 22 b5 01
```
- bCommand = 0x88 (CFRAME 0x80 | POLL 0x08)
- bExtOpCode = 0x01 (CONNECT)
- bMsgID = 0, bRspId = 0
- dwCurrentProtocolVersion = 0x00010006
- dwSessID = 0xD184C158
- tTimestamp = 0x01B522DD

### CONNECTED (server -> client), frame 180 — 16 bytes
```
88 02 00 00 06 00 01 00 58 c1 84 d1 dc 22 b5 01
```
- bExtOpCode = 0x02 (CONNECTED), bCommand still 0x88 (POLL set)

### CONNECTED (client -> server), frame 181 — 16 bytes
```
80 02 01 00 06 00 01 00 58 c1 84 d1 e1 22 b5 01
```
- bCommand = 0x80 (CFRAME, NO POLL), bExtOpCode = 0x02, bMsgID = 1

### KeepAlive (both directions), frames 182/183 — 8 bytes
```
3f 02 00 00 58 c1 84 d1
```
- bCommand = 0x3F (DATA|RELIABLE|SEQUENTIAL|POLL|NEW_MSG|END_MSG)
- bControl = 0x02 = **KEEPALIVE_OR_CORRELATE**
- bSeq = 0, bNRcv = 0
- dwSessID = 0xD184C158 (at offset 4), NO application payload

### Core connect-info exchange (DFRAMEs, command 0x7F)

Frame 184 (client -> server, 214-byte payload): `7f 00 01 01` then
`c1 00 00 00 ...` = **DN_MSG_INTERNAL_PLAYER_CONNECT_INFO (0xC1)**.

Frame 185 (server -> client, 265-byte payload): `7f 00 01 02` then
`c2 00 00 00 e8 00 00 00 ...` = **DN_MSG_INTERNAL_SEND_CONNECT_INFO (0xC2)**,
with dwReplyOffset = 0xE8 at offset 8-11.

Frame 186 (client -> server, 8-byte payload): `7f 00 02 02` then
`c3 00 00 00` = **DN_MSG_INTERNAL_ACK_CONNECT_INFO (0xC3)** — the entire payload.

This is the exchange in [MC-DPL8CS] §§2.2.1.1-2, 2.2.1.4, 2.2.1.8, 3.1.5.1.

### SACK (server -> client), frame 188 — 12 bytes
```
80 06 01 00 02 03 00 00 dd 22 b5 01
```
- bCommand = 0x80 (CFRAME, no POLL)
- bExtOpCode = 0x06 (SACK)
- bFlags = 0x01 (RESPONSE)
- bRetry = 0x00
- bNSeq = 0x02, bNRcv = 0x03
- 2 bytes padding (0x00 0x00)
- tTimestamp = 0x01B522DD

### Post-connect steady state

Periodic KeepAlive (`3f 02 <seq> <nrcv> <sessid>`) and SACK (`80 06 01 00 <nseq>
<nrcv> 00 00 <timestamp>`) pairs continue every ~170 frames — the connection is
established and maintained.

## Confirmed bControl flag values ([MC-DPL8R] §2.2.2)

| Flag                    | Value |
|-------------------------|-------|
| RETRY                   | 0x01  |
| KEEPALIVE_OR_CORRELATE  | 0x02  |
| COALESCE                | 0x04  |
| END_STREAM              | 0x08  |
| SACK1                   | 0x10  |
| SACK2                   | 0x20  |
| SEND1                   | 0x40  |
| SEND2                   | 0x80  |

KEEPALIVE_OR_CORRELATE=0x02 is byte-mapped: the KeepAlive frame has bControl=0x02
and the session id at offset 4. END_STREAM=0x08 is byte-mapped: the 4-byte
end-stream frames. The rest are from the published [MC-DPL8R] flag table.

## Frame classification

A frame is a CFRAME iff `(bCommand & 0x80) AND NOT (bCommand & 0x01)`. A DFRAME
has DATA (0x01) set. 0x80 alone is USER_2 in a DFRAME — do NOT classify on 0x80
before checking DATA.
