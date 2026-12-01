import json
import socket
import threading
import time

class P2PNode:
    def __init__(self, local_port: int, is_host: bool, max_players: int = 2, host_addr: tuple[str, int] | None = None):
        # Setup
        self.is_host = is_host
        self.max_players = max(2, min(4, max_players))
        self.player_slot = 1 if is_host else None
        self.host_addr = host_addr

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", local_port))

        self.addr_to_slot: dict[tuple[str, int], int] = {}
        self.slot_packets: dict[int, dict] = {}
        self.latest_seq: dict[int, int] = {}
        self.seq = 0
        self.running = True
        self.match_started = False

        threading.Thread(target=self._listen_loop, daemon=True).start()

    @property
    def connected_count(self) -> int:
        return 1 + len(self.addr_to_slot) if self.is_host else len(self.slot_packets)

    @property
    def is_lobby_full(self) -> bool:
        return self.connected_count >= self.max_players

    def set_max_players(self, count: int):
        if not self.is_host:
            return
        self.max_players = max(2, min(4, count))
        for addr, slot in list(self.addr_to_slot.items()):
            if slot > self.max_players:
                del self.addr_to_slot[addr]
                self.slot_packets.pop(slot, None)

    def send_start_match(self):
        if not self.is_host:
            return
        self.match_started = True
        pkt = json.dumps({"type": "START", "max_players": self.max_players}).encode("utf-8")
        for guest_addr in list(self.addr_to_slot.keys()):
            self.sock.sendto(pkt, guest_addr)

    def send_join_request(self):
        if self.is_host or self.host_addr is None:
            return
        pkt = json.dumps({"type": "JOIN"}).encode("utf-8")
        self.sock.sendto(pkt, self.host_addr)

    def _listen_loop(self):
        while self.running:
            try:
                raw, addr = self.sock.recvfrom(8192)
                pkt: dict = json.loads(raw.decode("utf-8"))
                msg_type = pkt.get("type", "FRAME")

                # --- Host branch ---
                if self.is_host:
                    if msg_type == "JOIN":
                        self._handle_guest_join(addr)   
                    elif msg_type == "FRAME" and addr in self.addr_to_slot:
                        slot = self.addr_to_slot[addr]
                        seq = pkt.get("seq", 0)

                        if seq > self.latest_seq.get(slot, -1):
                            self.latest_seq[slot] = seq
                            self.slot_packets[slot] = pkt


                # --- Guest branch ---
                else:
                    if msg_type == "WELCOME":
                        self.player_slot = pkt["slot"]
                        self.max_players = pkt["max_players"]
                    elif msg_type == "START":
                        self.max_players = pkt.get("max_players", self.max_players)
                        self.match_started = True
                    elif msg_type == "RELAY":
                        self.max_players = pkt.get("max_players", self.max_players)
                        self.match_started = True
                        seq = pkt.get("seq", 0)
                        if seq > self.latest_seq.get(1, -1):
                            self.latest_seq[1] = seq
                            self.slot_packets = {int(k): v for k, v in pkt["slots"].items()}
            except Exception:
                pass
        
    def _handle_guest_join(self, addr: tuple[str, int]):
        if addr in self.addr_to_slot:
            slot = self.addr_to_slot[addr]
        else:
            if len(self.addr_to_slot) >= self.max_players - 1:
                self.sock.sendto((json.dumps({"type": "FULL"})).encode("utf-8"), addr)
                return
            used_slots = set(self.addr_to_slot.values())
            slot = next(s for s in range(2, self.max_players + 1) if s not in used_slots)
            self.addr_to_slot[addr] = slot

        welcome = json.dumps({
            "type": "WELCOME",
            "slot": slot,
            "max_players": self.max_players,
        }).encode("utf-8")
        self.sock.sendto(welcome, addr)

    def send_frame(self, inputs: dict, host_sync: dict | None = None):
        if self.player_slot == None:
            return
        self.seq += 1

        if self.is_host:
            self.slot_packets[1] = {"inputs": inputs, "sync": host_sync}
            relay = json.dumps({
                "type": "RELAY",
                "seq": self.seq,
                "max_players": self.max_players,
                "slots": {str(k): v for k, v in self.slot_packets.items()},
            }).encode("utf-8")
            for guest_addr in list(self.addr_to_slot.keys()):
                self.sock.sendto(relay, guest_addr)
        elif self.host_addr is not None:
            pkt = json.dumps({
                "type": "FRAME",
                "seq": self.seq,
                "inputs": inputs,
            }).encode("utf-8")
            self.sock.sendto(pkt, self.host_addr)
    def stop(self):
        self.running = False
        try:
            self.sock.close()
        except Exception:
            pass