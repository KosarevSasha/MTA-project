# BM-02 correction 1 — DIAG-F11
Original run 48489855712 FAILED 1/12, 55s. BM02-02 read empty DOM before
async journal render. Independent archive 16373273578 SHA256
ed27857b0470e78a4e369429be6d41c7439a9568c2c8d7976b11186bf2d54e2c
matches GitHub; four entries, ZIP CRC passes. Original server.log shows
selected historical boot snapshot and events?after_seq=31&limit=100 HTTP200;
final.png shows IDLE, local stock 8, stored_count 131, page 100 records
range (31,131]. Evidence strongly supports test synchronization failure.
Replace navigation networkidle and stale status as completion criterion
with bounded exact row wait, matching actual successful HTTP response
and exact JSON sequences/through, boot identity and rendered range.
All 12 checks preserved; same target/OS/Python/browser. No runtime edits.
F11 OPEN pending repeat. No permanent archive yet.
