// Run from the repository root with Node 22 and pptxgenjs 4.0.1.
import pptxgen from 'pptxgenjs';
import fs from 'node:fs';
const ppt=new pptxgen();
ppt.layout='LAYOUT_WIDE'; ppt.author='Team 45'; ppt.title='P2P-CASP v1';
ppt.theme={headFontFace:'Arial',bodyFontFace:'Arial',lang:'en-US'};
const navy='102B43',teal='006C69',mint='83E0D0',gray='405C70',white='FFFFFF';
const csv=fs.readFileSync('docs/trial-data.csv','utf8').trim().split(/\r?\n/).map(x=>x.split(','));
const keys=csv.shift(),rows=csv.map(r=>Object.fromEntries(keys.map((k,i)=>[k,r[i]])));
const groups=['Baseline','5% loss','Delay','Churn'];
const vals=(g,k)=>rows.filter(r=>r.condition===g).map(r=>+r[k]);
const median=(g,k)=>vals(g,k).sort((a,b)=>a-b)[2];
const times=groups.map(g=>+median(g,'seconds').toFixed(3));
const trace=JSON.parse(fs.readFileSync('docs/retry.json','utf8'));
const spec='Team 45, P2P-CASP Mini-RFC, sections 2–5',study='Team 45, P2P-CASP Technical Report, pp. 4–7';
let s,number=0;
function text(str,x,y,w,h,z,opt={}){s.addText(str,{x,y,w,h,fontFace:'Arial',fontSize:z,margin:0,paraSpaceAfter:0,paraSpaceBefore:0,color:navy,valign:'middle',...opt})}
function notes(cue,source){s.addNotes('Notes\n'+cue+'\n\n\nSources\n'+source)}
function start(title,sub,src=study){s=ppt.addSlide();number++;
 text(title,.68,.48,12.08,.66,32,{bold:true,objectName:'Title'});
 text(sub,.7,1.28,12,.74,19,{color:gray,objectName:'Subtitle'});
 text(src,.7,6.95,11.3,.27,10.5,{color:gray,italic:true});
 text(String(number),12.1,6.9,.48,.32,12,{align:'right',bold:true,color:teal})}
function table(data,widths,y=2.32,height=.73){s.addTable(data.map((row,i)=>row.map((v,j)=>({text:String(v),options:{fill:i===0?navy:i%2?'E9F3F3':'F6F8FA',color:i?navy:white,bold:!i||!j,align:j&&typeof v==='number'?'right':'left'}}))),{x:.7,y,w:widths.reduce((a,b)=>a+b),colW:widths,rowH:height,fontFace:'Arial',fontSize:17,margin:[.07,.14,.07,.14],border:{type:'none'},valign:'middle',autoPage:false})}
function big(v,label,x,y,w){text(v,x,y,w,.82,43,{bold:true,color:teal});text(label,x,y+.96,w,1.22,19,{valign:'top'})}
function takeaway(msg){text(msg,.7,5.83,11.92,.78,19,{bold:true,color:teal})}
function chart(labels,values,percent){s.addChart(ppt.ChartType.bar,[{name:percent?'Share of peer deliveries':'Median assembly time (s)',labels,values}],{x:.58,y:2.25,w:7.85,h:4.12,barDir:'col',catAxisLabelFontFace:'Arial',valAxisLabelFontFace:'Arial',dataLabelFormatBold:true,dataLabelFormatColor:navy,dataLabelPosition:'outEnd',dataLabelFormatCode:percent?'0.00%':'0.000',dataLabelFormatFontFace:'Arial',dataLabelFormatFontSize:14,catAxisLabelFontSize:14,valAxisLabelFontSize:12,valAxisMinVal:0,valAxisMaxVal:percent?1.1:7,valAxisMajorUnit:percent?.25:1,valAxisLabelFormatCode:percent?'0%':'0',showValue:true,showLegend:false,showTitle:false,chartColors:percent?[teal]:[navy,navy,teal,navy],showCatName:false,showLine:false,showBorder:false,valGridLine:{color:'DCE6EB',size:.6}})}
s=ppt.addSlide();number++;s.background={color:navy};
text('Ain Shams University, Faculty of Engineering',.78,.68,11.8,.42,19,{color:mint,bold:true});
text('P2P-CASP v1',.72,1.78,12,1.22,65,{color:white,bold:true,objectName:'Title'});
text('Peer-to-peer map distribution over UDP',.78,3.14,12,.68,31,{color:white,objectName:'Subtitle'});
text('CSE361 Computer Networking     /     Team 45     /     Fall 2026',.78,4.28,12,.48,18,{color:mint});
text('Moustafa Ahmed Khalifa, Youssef Ayman Maher, Kirolos Samy William\nAhmed Mohamed Abdullah and Mohammed Shaaban Mahmoud',.78,5.57,12,1.06,17,{color:white});
notes('Can four clients share one map quickly enough to meet a five-second deadline when the server has only 50 kbit/s of upload capacity?',study+', title page and section 1.');
start('Can four clients finish in under five seconds?','Each client needs 256 chunks of 32 bytes. The server can send at most 50 kbit/s.','CSE361 Project Description, pp. 2–4. Team 45, Technical Report, equation 1.');
big('5.243 s','Minimum time for the server to send four full copies at a constant rate, before headers.',.7,2.5,5.58);
big('4.672 s','Slowest client assembly time across 20 baseline observations with peer sharing.',6.96,2.5,5.48);
takeaway('The server-only estimate assumes a common start. The experiment registered clients in sequence.');
notes('Four copies contain 262,144 bits. Divide by 50,000 bits per second. This model explains the constraint. We did not run a server-only control.','Technical Report, pp. 3 and 5. Maximum of slowest_s across the five baseline rows.');
start('Clients share chunks as soon as they verify them','The tracker introduces the peers and checks the final map. Clients exchange chunks directly.',spec);
table([['Stage','Sender','What the receiver learns'],['Registration','Tracker','The assigned ID and peer addresses'],['Availability','Peer','Which chunks the peer can supply'],['Transfer','Supplier','The chunk ID, digest prefix and data'],['Validation','Tracker','Whether the complete map digest matches']],[2.7,2.4,6.82],2.22,.66);
takeaway('A full 256-bit availability map takes 32 bytes. A peer with every chunk can describe it in two bytes using run-length encoding.');
notes('The client first registers with an empty PEER_REGISTER. The tracker replies with PEER_LIST. An all-ones bitmap encodes as a run of 32 bytes of value FF. Raw encoding wins on ties.',spec);
start('What travels in the 16-byte header?','Each UDP datagram carries one message. A 1,200-byte limit leaves 1,184 bytes for its payload.',spec);
table([['Byte offsets','Fields and widths','Purpose'],['0–5','KMAP (4), version (1), type (1)','Identify the protocol and operation'],['6–9','Sequence number (4)','Track packets from each sender'],['10–13','Peer ID (2), payload length (2)','Identify the sender and check size'],['14–15','Flags (1), header check (1)','Signal retries and detect errors']],[2.05,4.95,4.92],2.2,.68);
takeaway('A chunk reply adds a 2-byte ID, an 8-byte digest prefix and 32 data bytes. That makes 58 bytes before UDP and IPv4 headers.');
notes('One byte covers the nine message types. Two bytes cover the 1,184-byte payload limit. Four bytes give each sender a long sequence space. The check uses the low byte of CRC-32 over bytes 0 to 14. It does not authenticate the sender.',spec+', section 3.');
start('How a client chooses a supplier','Clients prefer a peer with a lower score. Recent delay and previous timeouts both affect the decision.',spec);
text('Score = smoothed round-trip time × (1 + 5 × timeout fraction)',.7,2.24,12,.6,23,{bold:true,color:teal});
table([['Supplier','Round-trip time','Timeouts','Score'],['Peer A','30 ms','2 of 10 requests','60 ms'],['Peer B','45 ms','0 of 10 requests','45 ms']],[2.25,3.25,3.8,2.62],3.11,.7);
takeaway('Peer B wins this example. If a reply takes longer than 500 ms, the client retries and prefers another available supplier.');
notes('This is a worked example. The first sample sets the RTT estimate. Later samples receive a weight of 25%. A client can keep eight requests outstanding, including at most two to the server. Chunk IDs allow out-of-order assembly and duplicate rejection.',spec+', sections 4 and 5.');
start('Four conditions, five trials each','We ran four clients and a tracker on one Ubuntu 24.04 host. Each trial had its own packet capture.');
table([['Condition','What changed','What we checked'],['Baseline','No impairment','Every client under 5 s and server at or below 50 kbit/s'],['Loss','5% random packet loss','Valid maps and at most 2% duplicates'],['Delay','100 ms delay with 20 ms jitter on clients 1 and 2','Clients 3 and 4 supply over 75% of peer deliveries'],['Departure','Stop client 2 near chunk 128 of 256','Survivor completion and evidence of rerouting']],[2.12,4.42,5.38],2.22,.83);
notes('Linux netem applied the impairments inside an isolated namespace. The harness used a fixed map seed of 42. It triggered termination after the progress log entry, so the actual kill could occur slightly later.',study+', Table 1. Linux QA run 51097267008.');
start('Delay produced the longest assembly times','Median assembly time in seconds across five trials per condition. Each trial contributes its median client time.');
chart(groups.map(x=>x==='Churn'?'Departure':x),times,false);
big('48.88','Peak server output in kbit/s across all 20 trials. The limit was 50 kbit/s.',8.8,2.53,3.83);
text('The five-second deadline applies to baseline trials only.',8.8,5.13,3.78,1.09,17,{color:gray});
notes('The baseline median and slowest individual client answer different questions. We checked the deadline per client. The bandwidth calculation sums server IPv4 bytes over rolling one-second windows.',study+', Table 2. docs/trial-data.csv, seconds and peak_kbps.');
start('A packet capture shows a successful retry','Loss trial 1, chunk '+trace.id+'. The same client requested the missing chunk again after its deadline.','Team 45, Linux QA run 51097267008, 5% loss trial 1. Times are relative to the original request.');
table([['Frame','Elapsed time','Message','UDP ports'],...trace.events],[1.65,2.7,3.65,3.92],2.35,.76);
takeaway('All 20 clients in the loss trials validated their maps. The captures show 555 retry requests, and client logs show zero duplicate chunks.');
notes('Open the loss capture and filter for frames '+trace.events.map(a=>a[0]).join(', ')+'. Compare the two-byte ID at payload offsets 16 and 17 and retry flag 0x04 at offset 14. A retry does not imply two copies arrived. The trace alone cannot identify which packet the network dropped.','Linux run 51097267008, fresh/experiments/scenario2_packet_loss/run1/traffic.pcap. Table 3 of the Technical Report.');
start('Peers 3 and 4 exceeded the 75% target','Their share of all peer deliveries in each delay trial excludes chunks from the server.');
chart([1,2,3,4,5].map(i=>'Trial '+i),vals('Delay','share34_pct').map(v=>v/100),true);
big('85.95%','Lowest combined share across the five delay trials.',8.8,2.5,3.82);
text('Faster peers may also have acquired useful chunks earlier.',8.8,4.91,3.8,1.35,18,{color:gray});
notes('The result agrees with the peer ranking rule. Availability also affects eligibility. To isolate the rule, repeat the experiment with random eligible-peer selection.',study+', Table 4. docs/trial-data.csv, share34_pct.');
start('All 15 survivors finished after client 2 left','The tracker validated all 75 expected maps across the four conditions. The five deliberate departures do not count as failures.');
big('0 retries','The five departure captures contain no requests with the retry flag.',.7,2.55,5.5);
big('Next test','Stop a peer while it owes a reply. Trace the timeout and the new supplier for that chunk.',6.89,2.55,5.72);
takeaway('The trials show that clients can finish on one host. They leave timeout-driven rerouting and performance across separate hosts unverified.');
notes('A departure between request bursts can leave no outstanding request to expire. Distinguish survivor progress from proof of the timeout path. Repeat on multiple hosts before generalizing.',study+', sections 5 and 6. Linux run 51097267008, departure trials 1–5.');
if(number!==10||rows.length!==20||vals('5% loss','retry_requests').reduce((a,b)=>a+b)!==555)throw Error('Review evidence');
await ppt.writeFile({fileName:'P2P-CASP-Presentation.pptx'});
