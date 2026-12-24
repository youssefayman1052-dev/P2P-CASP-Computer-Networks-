"""Build with python docs/mini_rfc.py after extracting casp-linux-evidence to evidence/."""
from pathlib import Path
from struct import unpack
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import simpleSplit
from scapy.all import PcapReader, UDP
import pymupdf

capture = next(Path('evidence').glob('**/scenario1*/run1/traffic.pcap'))
rows = []
with PcapReader(str(capture)) as packets:
    for frame, pkt in enumerate(packets, 1):
        if UDP not in pkt:
            continue
        u = pkt[UDP]
        data = bytes(u.payload)
        if 15001 not in (u.sport, u.dport) or data[:4] != b'KMAP':
            continue
        _, _, kind, seq, pid, size, flags, crc = unpack('!4sBBIHHBB', data[:16])
        assert size == len(data)-16
        rows.append((frame, float(pkt.time), u.sport, u.dport, kind, seq, data))
join = next(r for r in rows if r[4]==1)
listing = next(r for r in rows if r[4]==2)
bitmap = next(r for r in rows if r[4]==5 and r[2]!=5000 and r[3]==15001)
req, reply = next((a,b) for a in rows if a[4]==6 and a[2]==15001 and a[3]!=5000
                  for b in rows if b[0]>a[0] and b[4]==7 and b[2]==a[3] and b[3]==15001
                  and a[6][16:18]==b[6][16:18])
done = next(r for r in rows if r[4]==8)
ack = next(r for r in rows if r[4]==9 and r[6][16:]==bytes([1]))
cid = int.from_bytes(req[6][16:18], 'big')
def ms(r):
    return (r[1]-join[1])*1000

out = 'P2P-CASP-Mini-RFC.pdf'
c = Canvas(out, pagesize=(595,842), invariant=True)
c.setTitle('P2P-CASP v1 | Mini-RFC')
c.setAuthor('Team 45')
ink, teal, muted = '#132D45', '#00736E', '#49647A'
font, bold = 'Helvetica', 'Helvetica-Bold'
def line(x,y,s,size=11,face=font,color=ink):
    assert x+c.stringWidth(s,face,size)<560, s
    c.setFillColor(color)
    c.setFont(face,size)
    c.drawString(x,y,s)
def page(n,title):
    global y
    if n>1:
        c.showPage()
    line(46,797,'CSE361    /    COMPUTER NETWORKS                                      TEAM 45    /    FALL 2026',10,bold,teal)
    c.setStrokeColor(teal)
    c.line(46,783,549,783)
    line(46,742,title,23,bold)
    line(46,34,'P2P-CASP   /   VERSION 1                                       MINI-RFC     /     PROJECT 1                         0'+str(n)+'   /   06',9,bold,muted)
    y=707
def h(s):
    global y
    y-=8
    line(46,y,s,15,bold,teal)
    y-=24
def p(s):
    global y
    for part in simpleSplit(s,font,11.5,500):
        line(46,y,part,11.5)
        y-=16
    y-=10
def table(s):
    global y
    for i,row in enumerate(s.strip().splitlines()):
        c.setFillColor(ink if not i else ('#EAF3F4' if i%2 else '#F4F7FA'))
        c.rect(46,y-6,503,19,fill=1,stroke=0)
        line(54,y,row,9.5,'Courier','white' if not i else ink)
        y-=19
    y-=9

page(1,'P2P-CASP v1  /  Mini-RFC')
line(46,y,'Peer-to-Peer Content-Addressable Chunk Streaming Protocol',14,bold,teal)
y-=26
p('Ain Shams University   /   Faculty of Engineering   /   The Decentralized Cartographer')
h('Abstract')
p('P2P-CASP v1 distributes a map through a rate-limited server and cooperating clients. This specification defines the wire format, source selection and recovery rules. Across 20 Linux loopback trials [5], all 75 expected clients validated their maps. The experiment covers 5% random loss and one forced departure in separate conditions.')
h('1. Introduction')
p('Four clients need the same 64 x 64 map. A server capped at 50 kbit/s would have to send 32,768 useful bytes to deliver four full copies. Even without headers that takes 5.24 seconds. A client that already holds part of the map can supply that part to its neighbors while it continues downloading.')
p('Version 1 models the map as 256 independent 32-byte chunks. For seed 42, chunk i is the SHA-256 digest of the UTF-8 string 42:i:0 with i in decimal. The complete object contains 8,192 bytes. Chunk numbers identify requests and hashes check the returned bytes.')
p('The Python implementation uses standard-library UDP sockets over IPv4 [1]. Packets may be lost, duplicated, delayed or reordered. Peers share a trusted network and a stable map. The assumed path MTU is at least 1,228 bytes including IPv4 and UDP headers without options.')
h('2. Protocol Architecture')
p('The tracker at 127.0.0.1 port 5000 assigns IDs, distributes endpoints, supplies missing chunks and validates completed maps. Clients on ports 15001 through 15004 each act as requester and supplier. No client must finish before it can share a verified chunk.')
table('''Stage       Sender to receiver       Messages in order
Bootstrap   Client to tracker        PEER_REGISTER, then PEER_LIST in return
Discovery   Between peers            PEER_HEARTBEAT, HEARTBEAT_ACK, CHUNK_BITMAP
Transfer    Client to supplier       CHUNK_REQ, then CHUNK_DATA in return
Validation  Client to tracker        MAP_COMPLETE, then MAP_COMPLETE_ACK in return''')
p('Appendix A shows the client states. Appendix B traces a request and its matching reply.')

page(2,'3. Message Formats')
p('One UDP payload carries one CASP message. All integers are unsigned and use network byte order. The 16-byte header uses Python struct format !4sBBIHHBB. Offsets begin at zero.')
table('''Offset   Bytes   Field               Interpretation
 0        4      Magic               ASCII KMAP
 4        1      Version             1
 5        1      Type                1 through 9, as defined below
 6        4      Sequence            Sender counter for trace correlation
10        2      Peer ID             0 for tracker or unassigned client
12        2      Payload length      Datagram bytes minus 16
14        1      Flags               01 RLE, 02 CHOKED, 04 RETRANSMIT (hex)
15        1      Header check        zlib.crc32(header[0:15]) & 0xff''')
p('The check is the low byte of CRC-32. A receiver rejects a short header, bad magic, wrong version, failed check or inconsistent length. The 1,200-byte message limit leaves 1,184 bytes for the payload. CASP has no fragmentation or reassembly fields.')
h('Payloads and lengths')
table('''Type  Message             Format        Bytes    Contents in wire order
 1    PEER_REGISTER       empty            0     Source endpoint identifies client
 2    PEER_LIST           !HH + N*!H4sH  4+8N    Assigned ID, N, then ID, IPv4, port
 3    PEER_HEARTBEAT      !Q               8     Monotonic timestamp in microseconds
 4    HEARTBEAT_ACK       !Q               8     Original timestamp echoed unchanged
 5    CHUNK_BITMAP        !32s or !BB*   2-32    Raw bits or count/value pairs
 6    CHUNK_REQ           !H               2     Chunk ID from 0 to 255
 7    CHUNK_DATA          !H8s32s         42     ID, SHA-256(data)[:8], data
 8    MAP_COMPLETE        !32s            32     SHA-256 of chunks in ID order
 9    MAP_COMPLETE_ACK    !B               1     01 accepted, 00 rejected''')
h('Encoding example')
p('A request for chunk 42 carries hex 00 2a. Its reply places the ID at offsets 16-17, the digest prefix at 18-25 and data at 26-57. The reply costs 58 CASP bytes and 86 IPv4 bytes. In a raw bitmap, chunk 42 sets bit 2 of byte 5, giving mask 0x04. A peer list fits at most 147 entries.')
page(3,'4. Communication Procedures')
h('01    Join the swarm')
p('Bind one UDP socket. Send an empty PEER_REGISTER every 250 ms until PEER_LIST assigns an ID. Cache the listed addresses. Send heartbeat probes every 400 ms and echo incoming timestamps. Advertise changed availability at intervals of at least 120 ms.')
h('02    Request and serve chunks')
p('Skip IDs already stored or in flight. Prefer a live peer advertising the missing ID. Fill up to eight request slots, at most two targeting the server. A supplier returns a CHUNK_DATA message if it holds the ID. The receiver checks the digest prefix, stores the first valid copy by ID and updates its bitmap. Out-of-order arrivals fill independent slots. Later copies count as duplicates.')
h('03    Recover from loss or departure')
p('At 500 ms without a reply, release the slot, record a timeout and request the ID again with RETRANSMIT. Prefer a different source when available. Other chunks continue independently. A silent peer becomes stale after 1.5 seconds. The tracker times out incomplete peers after 5 seconds. A CHOKED bitmap temporarily excludes a source for 300 ms.')
h('04    Validate and close')
p('Concatenate chunks 0 through 255, hash the result and send MAP_COMPLETE. Retry every 250 ms until a positive acknowledgment arrives. A zero status leaves the client unvalidated. After acceptance the client serves peers for two more seconds, then closes its socket.')
h('5. Reliability & Performance Features')
p('A heartbeat sent at 1,000,000 microseconds and echoed back at 1,080,000 gives an 80 ms round trip. The first sample initializes the estimate. Subsequent estimates use 0.75 times the previous value plus 0.25 times the sample. A 40 ms estimate therefore becomes 50 ms. The course sets a fixed 500 ms deadline [6]. The estimate ranks sources and does not change the deadline.')
p('The eight-slot window permits about 40 replies per second at 200 ms round-trip time if each slot stays busy. Transferring 256 chunks then takes roughly 6.4 seconds. This estimate ignores startup, retries and processing time.')

page(4,'5. Reliability & Performance Features')
h('Mechanism 1    Adaptive bitmap encoding')
p('Each bit represents one chunk, least significant bit first. Encode consecutive equal bytes as unsigned count and value pairs. Use the RLE flag only if this saves space. A full map becomes hex 20 ff, reducing 32 bytes to two. An alternating byte pattern would expand to 64 bytes, so the sender keeps the raw bitmap. Decoding must yield exactly 32 bytes.')
h('Mechanism 2    Peer selection under loss')
p('Rank eligible peers by increasing smoothed RTT multiplied by (1 + 5 x timeouts / requests). Use a zero penalty before any request and a 50 ms estimate before any sample. A 30 ms peer with two timeouts in ten requests scores 60 ms. A reliable 45 ms peer wins, even though its measured delay is higher.')
p('BitTorrent [3] also advertises pieces, but its choking strategy emphasizes upload exchange. For a short map transfer, heartbeat delay and request failures provide early evidence of path quality. Compact snapshots let a later advertisement repair missed availability information.')
h('Server fallback and pacing')
p('For unadvertised chunks, client k favors IDs congruent to (k - 1) modulo four. Clients 1 and 2 initially prefer IDs 0 and 1 respectively. This spreads the first copies across peers while allowing a client to fetch other stripes if a participant leaves.')
p('The server queues up to 12 data requests and can signal overload with CHOKED. A token bucket starts at 125 bytes, holds 250 and replenishes at 5,625 bytes/s. Each packet consumes its CASP length plus 28 bytes. Control traffic also consumes tokens. The 45 kbit/s refill leaves headroom under the 50 kbit/s ceiling.')
h('6. Experimental Evaluation Plan')
p('Use the same seed, ports, map and server budget for five fresh runs in each of four conditions. Start capture before registration. Retain all 20 PCAPs, client logs and server CSVs. Compare each impairment with the clean four-client baseline and treat the deliberate departure separately from failures.')

page(5,'6. Experimental Evaluation Plan')
h('Reproduction on Linux')
p('Run the suite on Ubuntu with iproute2, tcpdump and the Python dependencies. The commands below the first line document the separate loss and delay trials inside the isolated namespace [4].')
table(r'''Automated suite    /    start from the repository root
sudo unshare --net -- "$(command -v python3)" scripts/run_qa.py /tmp/casp-qa-01
Loss only          /    clean up with tc qdisc del dev lo root
tc qdisc add dev lo root netem loss 5%
Delay only         /    clean up with tc qdisc del dev lo root
tc qdisc add dev lo root handle 1: prio bands 3
tc qdisc add dev lo parent 1:1 handle 10: netem delay 100ms 20ms
for port in 15001 15002; do
  for field in sport dport; do
    tc filter add dev lo protocol ip parent 1: prio 1 u32 match ip protocol 17 0xff \
      match ip $field $port 0xffff flowid 1:1
  done
done''')
p('On Windows or macOS, run the Linux QA workflow on a hosted Ubuntu runner. This preserves the same packet filters without requiring local WSL. For churn, stop client 2 at the 128-chunk progress mark with no network impairment.')
h('Measurements and observed results')
p('Aggregate client medians across five runs using minimum, median, maximum and sample variance [5]. Check individual assembly times, duplicate rates and validation separately. Sum server IPv4 bytes over rolling seconds and multiply by eight.')
table('''Table 1. Linux trials [5]        Validated clients      Maximum completion time
Clean baseline                    20 / 20                    4.672 s
5% random loss                    20 / 20                    5.727 s
Delay on clients 1 and 2          20 / 20                    7.210 s
Client 2 departs                  15 / 15 survivors          4.761 s''')
p('Clients 3 and 4 supplied 85.95% to 92.59% of peer-delivered chunks under delay, above the 75% target. The peak rolling server rate was 48.88 kbit/s. Assembly time excludes the final ACK.')
page(6,'7. Example Use Case Walkthrough')
p(f'Client 1 registers on port 15001. At {ms(listing):.3f} ms the tracker returns a peer list. The client asks port {req[3]} for chunk {cid} and receives the matching 58-byte response {ms(reply)-ms(req):.3f} ms later. After collecting all 256 chunks it sends a digest. At {ms(ack):.3f} ms the tracker confirms success with status 01. The client can now finish its two-second seeding period.')
h('8. Limitations & Future Work')
p('A digest sent with its data cannot authenticate a supplier. A bad map can leave the client retrying validation without identifying the wrong chunk. A trusted chunk manifest could support selective repair. Future tests should compare adaptive deadlines and congestion control [2] on separate hosts with different path MTUs.')
h('9. References')
for tag,url in [('1   UDP','https://www.rfc-editor.org/rfc/rfc768'),('2   UDP Usage Guidelines','https://www.rfc-editor.org/rfc/rfc8085'),('3   BitTorrent, BEP 3','https://www.bittorrent.org/beps/bep_0003.html'),('4   Linux traffic control','https://man7.org/linux/man-pages/man8/tc-netem.8.html')]:
    line(46,y,tag,10,bold)
    line(211,y,url,10,font,teal)
    c.linkURL(url,(211,y-2,540,y+10))
    y-=15
line(46,y,'5   Team 45. Linux QA data and technical report, 22 Dec 2026. Run 51097267008, commit 47ed42e.',10)
c.linkURL('https://github.com/youssefayman1052-dev/P2P-CASP-Computer-Networks-/actions/runs/51097267008',(46,y-2,544,y+10))
y-=15
line(46,y,'6   Ain Shams University. CSE361 Project Description, Fall 2026, pp. 2-4 and 9-11.',10)
y-=20
h('Appendix A    Client state diagram')
for i,(state,event) in enumerate([('Register','Peer list'),('Active','256 chunks'),('Validate','ACK 01'),('Seeding','2 s elapsed'),('Closed','')]):
    x=46+111*i
    c.setFillColor('#E2F1F0')
    c.roundRect(x,y-8,59,23,4,fill=1,stroke=0)
    line(x+8,y,state,10,bold)
    if event:
        c.setStrokeColor(teal)
        c.line(x+59,y+3,x+110,y+3)
        for dy in [-3,3]:
            c.line(x+105,y+3+dy,x+110,y+3)
        line(x+61,y-8,event,8,font,muted)
y-=29
line(46,y,'Self-loops occur on registration retry, active request timeout and validation retry respectively.',10)
y-=23
h('Appendix B    Baseline run 1, traffic.pcap [5]')
trace='Frame    Elapsed ms    UDP source > dest     Message               Sequence    CASP B'
for r in sorted([join,listing,bitmap,req,reply,done,ack]):
    name=['','PEER_REGISTER','PEER_LIST','','','CHUNK_BITMAP','CHUNK_REQ','CHUNK_DATA','MAP_COMPLETE','MAP_COMPLETE_ACK'][r[4]]
    trace+=f'\n{r[0]:5}    {ms(r):10.3f}       {r[2]:5} > {r[3]:5}      {name:18}    {r[5]:6}       {len(r[6]):3}'
print(trace)
table(trace)
line(46,y,'Request bytes    '+req[6].hex(' '),10,'Courier',teal)
c.save()
d=pymupdf.open(out)
assert len(d)==6
text=' '.join(' '.join(page.get_text().split()) for page in d)
for i,title in enumerate(['Introduction','Protocol Architecture','Message Formats','Communication Procedures','Reliability & Performance Features','Experimental Evaluation Plan','Example Use Case Walkthrough','Limitations & Future Work','References'],1):
    assert f'{i}. {title}' in text,title
for pg in d:
    blocks=pg.get_text('blocks')
    assert all(b[0]>=0 and b[2]<=595 and b[3]<=842 for b in blocks)
    print('Verified page',pg.number+1,len(pg.get_text()),max(b[3] for b in blocks if b[1]<790))
    pg.get_pixmap().save(f'page-{pg.number+1}.png')
