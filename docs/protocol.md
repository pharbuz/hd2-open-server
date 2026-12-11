# Protocol specification (confirmed)

Status: pre-implementation. This file holds only CONFIRMED protocol facts with evidence.
Hypotheses live in `docs/reverse-engineering.md` until verified.

## 1. Transport

- UDP and TCP over WinSock 1.1 (WSOCK32.dll). [CONFIRMED: static imports]
- DirectPlay-8 message-id vocabulary (see below). [CONFIRMED: static strings]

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
- Challenge/response handshake confirmed by the string
  "No challenge value was received from the master server."
- Config keys: `bport`, `hostport`, `localport`.

_(Specific query strings, game id, ports, and challenge algorithm are unconfirmed.)_
