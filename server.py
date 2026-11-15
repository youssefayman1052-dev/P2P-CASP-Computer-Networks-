import socket
import time
from protocol import (
    unpack_packet, pack_packet, generate_synthetic_map,
    MSG_INIT, MSG_PEER_LIST, MSG_CHUNK_REQ, MSG_CHUNK_DATA, MSG_MAP_COMPLETE,
    PacketLogger
)

def run_server(host="127.0.0.1", port=5000):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((host, port))
    
    logger = PacketLogger("Server")
    map_data = generate_synthetic_map(seed=42)
    chunks = map_data["chunks"]
    
    active_peers = {}  # {peer_id: (ip, port)}
    completed_clients = set()
    
    print(f"[Server] Started on {host}:{port}, waiting for clients...")

    while True:
        try:
            data, addr = sock.recvfrom(2048)
            pkt = unpack_packet(data)
            logger.log("RECV", pkt["msg_type"], pkt["seq_num"], pkt["peer_id"], pkt["payload_len"], addr)
            
            msg_type = pkt["msg_type"]
            peer_id = pkt["peer_id"]
            
            if msg_type == MSG_INIT:
                # Register client
                active_peers[peer_id] = addr
                print(f"[Server] Client {peer_id} joined from {addr}")
                
                # Build peer list payload: format "peer_id:ip:port,peer_id:ip:port"
                peer_list_str = ",".join([f"{pid}:{ip}:{port}" for pid, (ip, port) in active_peers.items()])
                payload = peer_list_str.encode("utf-8")
                
                resp = pack_packet(MSG_PEER_LIST, seq_num=0, peer_id=0, payload=payload)
                sock.sendto(resp, addr)
                logger.log("SEND", MSG_PEER_LIST, 0, 0, len(payload), addr)

            elif msg_type == MSG_CHUNK_REQ:
                chunk_id = pkt["seq_num"]
                if chunk_id in chunks:
                    chunk_payload = chunks[chunk_id]
                    resp = pack_packet(MSG_CHUNK_DATA, seq_num=chunk_id, peer_id=0, payload=chunk_payload)
                    sock.sendto(resp, addr)
                    logger.log("SEND", MSG_CHUNK_DATA, chunk_id, 0, len(chunk_payload), addr)
                    
                    # Rate limiting delay to respect 50 kbps server cap (~12ms per 76-byte packet)
                    time.sleep(0.012)

            elif msg_type == MSG_MAP_COMPLETE:
                completed_clients.add(peer_id)
                print(f"[Server] MAP_COMPLETE received from Client {peer_id} ({len(completed_clients)}/4 finished)")
                if len(completed_clients) >= 4:
                    print("[Server] All clients finished successfully!")

        except Exception as e:
            print(f"[Server] Error: {e}")

if __name__ == "__main__":
    run_server()