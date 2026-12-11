# Protocol specification (confirmed)

Status: pre-implementation. This file holds only CONFIRMED protocol facts with evidence.
Hypotheses live in `docs/reverse-engineering.md` until verified.

## 1. Transport

- Game session: **standard Microsoft DirectPlay 8**, instantiated via COM
  (`CoCreateInstance`) with `CLSID_DirectPlay8Server/Client/Peer`; transport via the
  TCP/IP service provider (`CLSID_DP8SP_TCPIP`, also IPX + modem present).
  [CONFIRMED: static GUIDs in HD2DS.exe/HD2.exe — see docs/reverse-engineering.md §3.5]
- Wire protocol reference: Microsoft Open Specs `[MC-DPL8R]` (DirectPlay 8 Protocol:
  Reliable, over UDP) and `[MC-DPL8CS]` (Core and Service Providers).
- Server discovery: GameSpy over raw WinSock 1.1 (WSOCK32.dll), UDP. [CONFIRMED: static]

## 2. DirectPlay-8 message ids referenced by the game

The game's network layer names these DPN message ids (order as found in strings):

```
DPN_MSGID_TERMINATE_SESSION
DPN_MSGID_SERVER_INFO
DPN_MSGID_SEND_COMPLETE
DPN_MSGID_RETURN_BUFFER
DPN_MSGID_REMOVE_PLAYER_FROM_GROUP
DPN_MSGID_RECEIVE
DPN_MSGID_PEER_INFO
DPN_MSGID_INDICATED_CONNECT_ABORTED
DPN_MSGID_INDICATE_CONNECT
DPN_MSGID_HOST_MIGRATE
DPN_MSGID_GROUP_INFO
DPN_MSGID_ENUM_HOSTS_RESPONSE
DPN_MSGID_ENUM_HOSTS_QUERY
DPN_MSGID_DESTROY_PLAYER
DPN_MSGID_DESTROY_GROUP
DPN_MSGID_CREATE_PLAYER
DPN_MSGID_CREATE_GROUP
DPN_MSGID_CONNECT_COMPLETE
DPN_MSGID_CLIENT_INFO
DPN_MSGID_ASYNC_OP_COMPLETE
DPN_MSGID_APPLICATION_DESC
DPN_MSGID_ADD_PLAYER_TO_GROUP
```

_(Wire encoding of these ids, plus any game-specific framing/checksums, is NOT yet
confirmed and is the subject of the next RE step.)_

## 3. Server discovery (GameSpy)

- Master server host template `%s.master.gamespy.com`, backups `%s.ms%d.gamespy.com`.
  Community-confirmed HD2 hosts: `hd2.master.gamespy.com` (69.10.30.248),
  `hd2.available.gamespy.com`, `hd2.ms14.gamespy.com` (69.10.30.247, CD-key auth).
  Master query port UDP 27900. [CONFIRMED: community]
- Challenge/response handshake confirmed by the string
  "No challenge value was received from the master server."
- Config keys: `bport`, `hostport`, `localport`.
- Query strings confirmed in HD2.exe (`.data`): `\basic\info\`, `\status\`,
  `\echo\test`, and the final-response template `final\queryid\1.1`.
  [CONFIRMED: static strings]
- Client port constants 11000–11009 present in HD2.exe. [CONFIRMED: static]

_(Game id string, exact challenge algorithm, and which of the 3 consecutive UDP
ports carries the query are still unconfirmed.)_
