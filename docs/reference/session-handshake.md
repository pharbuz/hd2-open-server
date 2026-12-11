# DirectPlay 8 session handshake — captured reference (2026-12-11)

Ground truth captured on the loopback interface (`captures/hd2_v4_loopback.pcapng`)
between the ORIGINAL HD2 client (60207) and ORIGINAL dedicated server (31568), in
`domain local` (LAN) mode with IPv6 disabled, so the session runs over IPv4.

## Enumeration (client 2302 <-> server 31567), before the session connect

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
- application GUID = 82b0e52a-a0cf-d411-9e1d-0050fc213de6
- session name = "testgame" (UTF-16-LE)

## Session connect (client 60207 <-> server 31568)

Client repeatedly sends a 12-byte frame (retry):
```
40fffecc05bce8f2fabc2800
```
Server responds with a large DFRAME (533-byte UDP frame, ~501-byte payload), also
repeated. First bytes:
```
153b36cc4dade8f2b2ad28ccc3551fcd4d1203cd4d5257a1089815cd4d5217cd...
```

## Observations / open questions

- Client frame bCommand = 0x40 (USER_1, no DATA bit, no CFRAME bit 0x80) — NOT a
  standard MC-DPL8R CONNECT CFRAME (0x88). Suspected SP-level (TCP/IP SP) preamble or
  a protocol-variant CONNECT; DECODE PENDING.
- Server frame bCommand = 0x15 (DATA|SEQUENTIAL|NEW_MSG), bControl = 0x3B — a DFRAME.
- Control-flag values in MC-DPL8R §2.2.2 (bControl): RETRY=0x02, KEEPALIVE_OR_CORRELATE=0x04;
  the remaining bits (COALESCE, END_STREAM, SACK1, SACK2, SEND1, SEND2) need the
  definitive table (spec text is jumbled) — verify against these frames.
