"""Generate the technical report from the fresh Linux QA data or the saved trial CSV."""
import csv, statistics as st
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import simpleSplit
import pymupdf

names=['Baseline','5% loss','Delay','Churn']
file=Path('trial-data.csv')
root=Path('evidence/fresh')
def read(path):
    with path.open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))

def extract():
    from scapy.all import PcapReader, IP, UDP
    clients=read(root/'analysis/client_metrics.csv')
    for r in read(root/'analysis/run_metrics.csv'):
        s,n=r['scenario'],r['run']
        idx=int(s[8])-1
        folder=root/'experiments'/s/('run'+n)
        group=[a for a in clients if a['scenario']==s and a['run']==n and a['completion_time_ms'] and float(a['completion_time_ms'])>0]
        assert len(group)==(3 if idx==3 else 4)
        tx=[]
        accepted=set()
        retries=0
        with PcapReader(str(folder/'traffic.pcap')) as cap:
            for packet in cap:
                if UDP not in packet or IP not in packet: continue
                u=packet[UDP]
                d=bytes(u.payload)
                if u.sport==5000:
                    tx.append((float(packet.time),packet[IP].len))
                    if d[:4]==b'KMAP' and d[5]==9 and d[16:]==bytes([1]): accepted.add(u.dport)
                if d[:4]==b'KMAP' and d[5]==6 and d[14]&4: retries+=1
        assert len(accepted)==len(group)
        left=size=peak=0
        for t,length in tx:
            size+=length
            while t-tx[left][0]>=1:
                size-=tx[left][1]
                left+=1
            peak=max(peak,size)
        yield dict(condition=names[idx],trial=n,validated=len(accepted),seconds=float(r['completion_time_ms'])/1000,
            slowest_s=max(float(a['completion_time_ms']) for a in group)/1000,
            peer_pct=100*float(r['p2p_transfer_ratio']),duplicates=float(r['duplicate_chunk_count']),
            max_duplicates=max(int(a['duplicate_chunk_count']) for a in group),
            overhead=float(r['signaling_overhead_ratio']),rtt_ms=float(r['mean_rtt_per_peer_ms']),
            share34_pct=float(r['unimpaired_peer_share_pct'] or 0) if idx==2 else '',
            peak_kbps=peak*.008, retry_requests=retries)
if root.exists():
    rows=list(extract())
    with file.open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
else:
    file=Path(__file__).with_name(file.name)
rows=read(file)
assert len(rows)==20
def vals(i,key='seconds'):
    v=[float(a[key]) for a in rows if a['condition']==names[i]]
    assert len(v)==5
    return v
def med(i,key='seconds'): return st.median(vals(i,key))
def change(i): return 100*(med(i)/med(0)-1)
share=vals(2,'share34_pct')
peak=max(max(vals(i,'peak_kbps')) for i in range(4))
dup=max(vals(1,'max_duplicates'))
assert sum(int(a['validated']) for a in rows)==75 and peak<=50 and min(share)>75 and dup<=5
for r in rows: print('Trial',*r.values())
output='P2P-CASP-Technical-Report.pdf'
c=Canvas(output,pagesize=(595,842),invariant=True)
c.setTitle('P2P-CASP v1 | Map distribution under loss, delay and peer departure')
c.setAuthor('Team 45 | Ain Shams University')
navy,green,gray,light='#122C45','#006B65','#435B70','#ECF3F6'
bold='Helvetica-Bold'
def txt(x,y,s,z=11,f='Helvetica',col=navy):
    assert x+c.stringWidth(s,f,z)<555,(s,x)
    c.setFont(f,z)
    c.setFillColor(col)
    c.drawString(x,y,s)
def rule(y):
    c.setStrokeColor(green)
    c.line(50,y,545,y)
def page(n,title):
    global y
    if n>1:
        print('Bottom',n-1,y)
        assert y>=47,y
        c.showPage()
    c.bookmarkPage(str(n))
    c.addOutlineEntry(title,str(n))
    txt(50,794,'AIN SHAMS UNIVERSITY    /    FACULTY OF ENGINEERING',10,bold,green)
    txt(447,794,'CSE361    /    2026',10,bold,green)
    rule(781)
    txt(50,742,title,22,'Times-Bold')
    rule(53)
    txt(50,34,'TEAM 45     /     P2P-CASP v1                                     FINAL TECHNICAL REPORT',9,bold,gray)
    txt(518,34,f'{n} / 8',10,bold)
    y=706
def h(s):
    global y
    y-=6
    txt(50,y,s,14,bold,green)
    y-=23
def p(s):
    global y
    for l in simpleSplit(s,'Times-Roman',12,491):
        txt(50,y,l,12,'Times-Roman')
        y-=16
    y-=10
def table(title,lines):
    global y
    txt(50,y,title,10,bold,green)
    y-=21
    for k,l in enumerate(lines):
        c.setFillColor(navy if k==0 else light if k%2 else '#F8FAFB')
        c.rect(50,y-6,495,19,fill=1,stroke=0)
        txt(57,y,l,9.6,'Courier','white' if not k else navy)
        y-=19
    y-=11

def plot(title,key,lo,hi,unit,threshold=None):
    global y
    txt(50,y,title,10,bold,green)
    y-=22
    def X(v): return 133+330*(v-lo)/(hi-lo)
    for j in range(5):
        v=lo+(hi-lo)*j/4
        x=X(v)
        c.setStrokeColor('#CFDCE2')
        c.line(x,y-94,x,y+5)
        txt(x-7,y-108,f'{v:g}',9,col=gray)
    if threshold:
        c.setStrokeColor('#A7482B')
        c.setDash(3,2)
        c.line(X(threshold),y-94,X(threshold),y+5)
        c.setDash()
    for i,label in enumerate(names):
        z=y-10-i*23
        txt(50,z,label,10,bold)
        for j,v in enumerate(vals(i,key)):
            assert lo<=v<=hi,(key,v)
            c.setFillColor(green)
            c.circle(X(v),z+3+(j-2)*3,1.65,fill=1,stroke=0)
        txt(479,z,f'{med(i,key):.3f}',10,bold)
    txt(481,y-108,unit,9,col=gray)
    y-=135

page(1,'P2P-CASP v1')
txt(50,681,'Map distribution under loss, delay',26,'Times-Bold')
txt(50,649,'and peer departure',26,'Times-Bold')
txt(50,608,'Project 1    /    The Decentralized Cartographer',14,bold,green)
txt(50,580,'Computer Networking    /    Fall 2026    /    22 December 2026',12)
y=509
h('Submitted by Team 45')
for name,sid in [('Moustafa Ahmed Khalifa','24P0353'),('Youssef Ayman Maher','24P0237'),('Kirolos Samy William','24P0280'),('Ahmed Mohamed Abdullah','24P0129'),('Mohammed Shaaban Mahmoud','25P0400')]:
    txt(50,y,name,13,'Times-Roman')
    txt(370,y,sid,12,'Courier')
    y-=30
y-=30
h('Submitted to')
p('Prof. Ayman Bahaa-Eldin and Dr. Karim Emara')
y-=48
h('Departmental course project   /   Phase 3')
p('Faculty of Engineering, Ain Shams University, Cairo, Egypt')

page(2,'Abstract')
p(f'Can four clients reconstruct the same 8,192-byte map in under five seconds when the server may transmit only 50 kbit/s? We evaluated P2P-CASP v1 using 20 Linux loopback trials. Five trials each tested a clean baseline, 5% random packet loss, delay on two clients and the forced departure of one client. We measured assembly time from client logs and verified server acknowledgments and outbound traffic in packet captures.')
p(f'The server emitted positive acknowledgments for all 75 expected clients. The slowest baseline assembly took {max(vals(0,"slowest_s")):.3f} s. The median of trial medians rose from {med(0):.3f} s at baseline to {med(2):.3f} s under delay. The two unaffected suppliers delivered at least {min(share):.2f}% of peer chunks in each delayed trial. Peak server traffic reached {peak:.3f} kbit/s over a rolling second. All 15 churn survivors finished. These results support feasibility on one host. They leave wide-area performance and the exact sequence of recovery events unresolved.')
p('Keywords     Peer-to-peer distribution, UDP, traffic shaping, packet loss, network emulation.')
h('Contents')
for label,num in [('1   Introduction and design rationale',3),('2   Experimental methodology',4),('3   Results: completion time and server traffic',5),('4   Results: peer selection and reliability',6),('5   Discussion and limitations',7),('6   Conclusions and recommendations',8),('References and reproducibility notes',8)]:
    txt(50,y,label,11)
    txt(523,y,str(num),11,bold)
    c.linkRect('',str(num),(50,y-3,540,y+12),relative=0,thickness=0)
    y-=19
h('Figures and tables')
p('Figures 1 and 2 show assembly times and peak server traffic (p. 5). Figure 3 shows peer contributions (p. 6). Tables 1-4 cover experimental conditions (p. 4), timing dispersion (p. 5), network metrics and the delayed trials (p. 6).')
page(3,'1. Introduction and design rationale')
h('1.1   Problem statement')
p('A central server can distribute four copies of a small map, but a strict upload budget makes the deadline difficult. Each map contains 256 chunks of 32 bytes. Even if packets carried no headers, delivering every byte from a single source would require at least')
txt(82,y,'T = 4 x 256 x 32 x 8 / 50,000 = 5.24288 s',13,'Times-Italic')
txt(506,y,'(1)')
y-=27
p('Equation (1) assumes a common start, a continuous rate cap and four complete transmissions. It provides a lower bound for that model. The trials stagger client registration, so the bound cannot substitute for a measured server-only control. The practical question is how much work clients can share while the server stays within its budget [1].')
h('1.2   Protocol and related work')
p('UDP preserves message boundaries but leaves ordering and recovery to the application [2, 3]. The tracker supplies endpoints and seeds chunks. Each client advertises its current holdings in a 256-bit bitmap. It can serve a verified chunk immediately. This resembles the piece exchange used in BitTorrent [4]. For this small object, P2P-CASP sends complete availability snapshots and compresses consecutive equal bytes when the encoded form is smaller.')
p('Each client keeps up to eight requests outstanding, including at most two to the server. It ranks eligible peers by smoothed round-trip time (RTT) multiplied by one plus five times the timeout fraction. A missed 500 ms deadline releases a request slot. The client prefers another supplier on retry. The server verifies a SHA-256 digest over the complete ordered map [5].')
h('1.3   Research questions and expectations')
p('RQ1. Can every baseline client assemble the map in under five seconds while server output stays within 50 kbit/s? RQ2. Does the map still validate under 5% loss while duplicate delivery stays at or below 2%?')
p('RQ3. Under asymmetric delay, do clients 3 and 4 supply more than 75% of peer transfers? RQ4. When client 2 exits halfway through assembly, do the other clients complete, and what evidence identifies the recovery mechanism? These thresholds come from the project brief [1].')

page(4,'2. Experimental methodology')
h('2.1   Design and controls')
p('We analyzed the complete fresh series from Linux QA run 51097267008 [6]. A trial consisted of a new tracker, four clients and one tcpdump capture on an isolated loopback interface. The harness registered clients sequentially on UDP ports 15001-15004. It held the map seed at 42, server port at 5000 and application packet limit at 1,200 bytes. The four conditions ran in fixed order, five times each. No trial in this series was excluded.')
table('Table 1. Network interventions and acceptance criteria [1]',[
'Condition   Intervention                            Criterion',
'Baseline    No impairment                           Each <5 s, server <=50 kbit/s',
'5% loss     netem loss 5% on loopback               Valid maps, duplicates <=2%',
'Delay       100 ms, 20 ms jitter on clients 1, 2    Peer 3 + 4 share >75%',
'Churn       Kill client 2 at 128-chunk log marker   Recovery by three survivors'])
p('The delay filters matched UDP source or destination ports 15001 and 15002 [7]. Client 2 could progress between the log marker and process termination. Each churn trial therefore tests departure near halfway. The killed client is excluded from survivor statistics by design.')
h('2.2   Measurement and aggregation')
p('Assembly time runs from client initialization to storage of the last unique chunk. Positive MAP_COMPLETE_ACK packets provide separate evidence of server validation. For each trial we use the median across completing clients. We summarize the five trial medians by minimum, median, maximum and sample variance with divisor four. Clients share a network, so we treat the trial as the unit of analysis.')
p('To test the cap, we sum IPv4 total lengths for UDP packets from port 5000 in each interval (t - 1 s, t] ending at a server packet. Multiplying bytes by 0.008 gives decimal kbit/s. The peak includes IP and UDP headers and excludes link-layer framing. We check the baseline deadline against every client and report the slowest separately.')
h('2.3   Evidence quality')
p('The analysis uses all 20 captures and the corresponding client logs. Earlier development runs used different pacing or run selection and remain outside this series. All comparisons are descriptive. Five repetitions provide limited information about rare failures or the tails of a distribution.')

page(5,'3. Results: completion time and server traffic')
plot('Figure 1. Median client assembly time per trial (s)', 'seconds',0,8,'s',5)
p('Each dot represents one trial. Small vertical offsets separate repeated observations. The right column gives the median of five trials. The dashed line marks the five-second baseline criterion. Table 2 retains the slowest individual client as a separate check.')
table('Table 2. Dispersion of trial medians and maximum individual assembly time',[
'Condition       Minimum s    Median s    Maximum s    Variance s^2    Slowest s']+[
f'{names[i]:12} {min(vals(i)):11.3f} {med(i):11.3f} {max(vals(i)):12.3f} {st.variance(vals(i)):15.6f} {max(vals(i,"slowest_s")):12.3f}' for i in range(4)])
plot('Figure 2. Maximum server IPv4 traffic in a rolling one-second window (kbit/s)','peak_kbps',40,56,'kbit/s',50)
p(f'Figure 2 uses an expanded horizontal scale to show headroom below the dashed 50 kbit/s ceiling. The largest observed value was {peak:.3f} kbit/s. All 20 baseline client observations met the deadline. The smallest time margin was {5-max(vals(0,"slowest_s")):.3f} s.')
p(f'Relative to the baseline median, assembly time changed by {change(1):+.1f}% with loss, {change(2):+.1f}% with delay and {change(3):+.1f}% among churn survivors. The churn comparison uses three survivors per trial, so it also reflects a change in demand.')

page(6,'4. Results: peer selection and reliability')
plot('Figure 3. Percentage of first accepted chunks supplied by peers','peer_pct',0,100,'%')
p('Each dot is a trial median, with the median across trials at right. The peer fraction uses all accepted chunks as its denominator. Table 4 instead asks which peer supplied a chunk, excluding server deliveries.')
table('Table 3. Median of five trial medians and total retry requests across five captures',[
'Condition       Peer %      RTT ms     Control B/B    Duplicates    Retries (sum)']+[
f'{names[i]:11} {med(i,"peer_pct"):10.2f} {med(i,"rtt_ms"):11.2f} {med(i,"overhead"):14.3f} {med(i,"duplicates"):13.1f} {sum(vals(i,"retry_requests")):15.0f}' for i in range(4)])
p('RTT averages the peer means within each client, excluding the tracker. Control bytes count heartbeat, echo and bitmap messages sent and received per useful map byte. Duplicate counts measure redundant arrivals. Retries count captured requests carrying the retransmission flag, including requests that never elicited a duplicate.')
table('Table 4. Delayed trials, with peer deliveries from clients 3 and 4 pooled within each trial',[
'Trial                 1            2            3            4            5',
'Share (%)    '+''.join(f'{v:13.2f}' for v in share),
'Assembly (s) '+''.join(f'{v:13.3f}' for v in vals(2))])
p(f'The lowest share was {min(share):.2f}%, clearing the target by {min(share)-75:.2f} percentage points. Every loss client validated. The maximum duplicate count was {int(dup)} per client, or {dup/256*100:.2f}% relative to 256 required chunks. This denominator is conservative compared with counting all arrivals.')
p(f'In the churn condition, 15 of 15 survivors validated. Across these captures, {int(sum(vals(3,"retry_requests")))} requests carried the retry flag. A flag alone cannot establish that the departure caused a particular timeout.')
page(7,'5. Discussion and limitations')
h('5.1   Why delay matters')
p('The largest increase in median assembly time occurred when two clients experienced additional delay (Table 2). A request and its response may each cross the delayed queue. With a 200 ms round trip, eight occupied slots can deliver about 40 chunks per second. At that rate a client would need roughly 6.4 seconds for 256 chunks. This estimate assumes continuously occupied slots, one response per request and no losses.')
p('The high contribution of clients 3 and 4 in Table 4 is consistent with the ranking rule. It does not isolate the effect of that rule. Faster peers can also accumulate useful chunks earlier, making them eligible for more requests. A controlled comparison with random selection would help separate supply from selection.')
h('5.2   Variation, loss and departure')
p(f'The baseline spread between the largest and smallest trial medians was {max(vals(0))-min(vals(0)):.3f} s. Under loss it was {max(vals(1))-min(vals(1)):.3f} s. Which packet is lost matters. A missing bitmap may be replaced by another advertisement, while a lost final chunk can leave a client waiting for the 500 ms timer. Kernel scheduling and registration order may also contribute. These explanations were not varied independently.')
p('A successful survivor can finish without having an outstanding request to the departing client. Completion therefore establishes progress under the observed departures. To verify the full recovery sequence, log the last request to client 2, its expiration, the stale-peer update, the replacement supplier and the matching response for the same chunk.')
h('5.3   Validity and scope')
p('All processes shared one host. Loopback excludes physical link contention, wireless interference, independent host clocks and router queues. The same seed and short map limit generalization. Fixed condition order may confound comparisons with changes in runner load. No test here establishes behavior on Windows or on a multi-host LAN.')
p('The 50 kbit/s test covers one-second windows. Shorter bursts are possible. Pacing reserves 10% of the configured ceiling after an earlier development run exceeded it [6]. Reusing the same scenarios for tuning and evaluation makes independent replication important.')

page(8,'6. Conclusions and recommendations')
p(f'Four clients assembled the baseline map within five seconds in all five trials. The maximum observed one-second server rate across conditions was {peak:.3f} kbit/s. Loss trials met both the validation and duplicate criteria. Unimpaired peers exceeded the 75% share threshold in every delayed trial. All churn survivors finished, but the exact timeout and reassignment sequence still requires direct verification.')
p('The next experiment should force a departure while a known request is outstanding. Compare the current ranking rule with random eligible-peer selection on separate hosts, randomize condition order and retain paired seeds. This would test whether the ranking rule itself changes completion time.')
h('Reproducibility notes')
p('We used Ubuntu 24.04, CPython 3.12, Matplotlib 3.10.3, Scapy 2.6.1, tcpdump and iproute2. At commit 47ed42e, run the following from the repository root on a disposable Linux host with the dependencies installed. Use a fresh output path. The namespace isolates traffic shaping from the host network.')
for cmd in ['python3 -m unittest -v tests/test_qa.py','sudo unshare --net -- "$(command -v python3)" scripts/run_qa.py /tmp/casp-qa-01']:
    txt(50,y,cmd,10,'Courier')
    y-=17
y-=5
p('The companion trial-data.csv preserves the plotted values. From the repository root, run python3 docs/technical_report.py with ReportLab and PyMuPDF installed to redraw the figures. Extract the evidence bundle under evidence/ to recompute the CSV with Scapy [6].')
h('References')
repo='https://github.com/youssefayman1052-dev/P2P-CASP-Computer-Networks-'
refs=[('Ain Shams University, CSE361 Project Description, Fall 2026, pp. 2-4, 9-11.',None),
('J. Postel, User Datagram Protocol, RFC 768, Aug. 1980. doi:10.17487/RFC0768.','https://www.rfc-editor.org/rfc/rfc768'),
('L. Eggert et al., UDP Usage Guidelines, RFC 8085, Mar. 2017. doi:10.17487/RFC8085.','https://www.rfc-editor.org/rfc/rfc8085'),
('B. Cohen, The BitTorrent Protocol Specification, BEP 3, 2008.','https://www.bittorrent.org/beps/bep_0003.html'),
('Team 45, P2P-CASP v1 Mini-RFC, CSE361, Dec. 2026, sections 2-5.',repo+'/blob/mohammed-shaaban-final-qa/docs/P2P-CASP-Mini-RFC.pdf'),
('Team 45, Linux QA run 51097267008, commit 47ed42e, Dec. 22, 2026. Dataset and logs.',repo+'/actions/runs/51097267008'),
('Linux iproute2, tc-netem(8), Network Emulator, Linux manual pages.','https://man7.org/linux/man-pages/man8/tc-netem.8.html')]
for j,(label,url) in enumerate(refs,1):
    txt(50,y,f'[{j}]',10,bold)
    txt(73,y,label,10.5,'Times-Roman',green if url else navy)
    if url: c.linkURL(url,(73,y-3,540,y+10))
    y-=18
assert y>=47,y
c.save()
d=pymupdf.open(output)
assert len(d)==8
for pg in d:
    assert all(0<=a and b>=0 and x<=595 and z<=842 for a,b,x,z,*_ in pg.get_text('blocks'))
    pg.get_pixmap().save(f'report-{pg.number+1}.png')
    print('Verified page',pg.number+1,len(pg.get_text()))
