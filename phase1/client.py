import socket
import sys
import time
from protocol import (
    unpack_packet, pack_packet, generate_synthetic_map,
    MSG_INIT, MSG_PEER_LIST, MSG_CHUNK_REQ, MSG_CHUNK_DATA, MSG_MAP_COMPLETE,
    TOTAL_CHUNKS, CHUNK_TTL_SEC, PacketLogger
)

def run_client(client_id: int, server_host="127.0.0.1", server_port=5000):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.1)  # Non-blocking check for receive loops
    
    server_addr = (server_host, server_port)
    logger = PacketLogger(f"Client_{client_id}")
    map_data = generate_synthetic_map(seed=42)
    hashes = map_data["hashes"]
    
    acquired_chunks = {}  # {chunk_id: chunk_bytes}
    peers = {}            # {peer_id: (ip, port)}
    
    print(f"[Client {client_id}] Initializing...")
    
    # Step 1: Send INIT to Server
    init_pkt = pack_packet(MSG_INIT, seq_num=0, peer_id=client_id)
    sock.sendto(init_pkt, server_addr)
    logger.log("SEND", MSG_INIT, 0, client_id, 0, server_addr)
    
    # Wait for PEER_LIST
    start_time = time.time()
    while not peers and (time.time() - start_time) < 3.0:
        try:
            data, addr = sock.recvfrom(2048)
            pkt = unpack_packet(data)
            logger.log("RECV", pkt["msg_type"], pkt["seq_num"], pkt["peer_id"], pkt["payload_len"], addr)
            if pkt["msg_type"] == MSG_PEER_LIST:
                peer_str = pkt["payload"].decode("utf-8")
                if peer_str:
                    for entry in peer_str.split(","):
                        pid, ip, prt = entry.split(":")
                        if int(pid) != client_id:
                            peers[int(pid)] = (ip, int(prt))
                print(f"[Client {client_id}] Discovered peers: {peers}")
        except socket.timeout:
            pass

    # Step 2: Request all 256 chunks from Server / Peers
    target_chunk = 0
    request_timers = {}  # {chunk_id: send_timestamp}
    
    while len(acquired_chunks) < TOTAL_CHUNKS:
        now = time.time()
        
        # Request new chunks if we have fewer than 256 and aren't waiting on too many
        while target_chunk < TOTAL_CHUNKS and target_chunk not in acquired_chunks and len(request_timers) < 10:
            req_pkt = pack_packet(MSG_CHUNK_REQ, seq_num=target_chunk, peer_id=client_id)
            sock.sendto(req_pkt, server_addr)
            logger.log("SEND", MSG_CHUNK_REQ, target_chunk, client_id, 0, server_addr)
            request_timers[target_chunk] = now
            target_chunk += 1

        # Check for incoming packets
        try:
            data, addr = sock.recvfrom(2048)
            pkt = unpack_packet(data)
            logger.log("RECV", pkt["msg_type"], pkt["seq_num"], pkt["peer_id"], pkt["payload_len"], addr)
            
            if pkt["msg_type"] == MSG_CHUNK_DATA:
                chunk_id = pkt["seq_num"]
                if chunk_id not in acquired_chunks:
                    acquired_chunks[chunk_id] = pkt["payload"]
                    if chunk_id in request_timers:
                        del request_timers[chunk_id]
        except socket.timeout:
            pass

        # Check for 500ms timeouts (TTL recovery)
        timed_out_chunks = [cid for cid, sent_time in request_timers.items() if (now - sent_time) > CHUNK_TTL_SEC]
        for cid in timed_out_chunks:
            # Retry request
            req_pkt = pack_packet(MSG_CHUNK_REQ, seq_num=cid, peer_id=client_id)
            sock.sendto(req_pkt, server_addr)
            logger.log("SEND", MSG_CHUNK_REQ, cid, client_id, 0, server_addr)
            request_timers[cid] = time.time()

    # Step 3: Map Complete
    print(f"[Client {client_id}] Map assembled 100%! Sending MAP_COMPLETE.")
    comp_pkt = pack_packet(MSG_MAP_COMPLETE, seq_num=0, peer_id=client_id)
    sock.sendto(comp_pkt, server_addr)
    logger.log("SEND", MSG_MAP_COMPLETE, 0, client_id, 0, server_addr)
    
    logger.close()
    sock.close()

if __name__ == "__main__":
    cid = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    run_client(cid)