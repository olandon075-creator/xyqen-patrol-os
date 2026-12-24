// XYQEN Go Web crypto — clean-room, no vendor code. Key never leaves page.
// AES-128 ECB (WebCrypto has no ECB), MD5 (validation), RSA PKCS#1 v1.5
// encrypt (WebCrypto is OAEP-only), AES-GCM via WebCrypto.
'use strict';
const XGCrypto = (() => {
  const te = new TextEncoder(), td = new TextDecoder();
  const b64e = b => btoa(String.fromCharCode(...new Uint8Array(b)));
  const b64d = s => Uint8Array.from(atob(s.trim()), c => c.charCodeAt(0));
  const hexd = s => { s = s.trim().toLowerCase(); if (!/^[0-9a-f]*$/.test(s) || s.length % 2) throw new Error('bad hex'); const o = new Uint8Array(s.length/2); for (let i=0;i<o.length;i++) o[i]=parseInt(s.substr(i*2,2),16); return o; };
  const hexe = b => [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');

  // ---- AES-128 (S-box generated via GF(2^8) inverse + affine) ----
  const S = new Uint8Array(256), Si = new Uint8Array(256);
  (() => { const p=new Uint8Array(512),q=new Uint8Array(256); let x=1;
    for(let i=0;i<255;i++){p[i]=x;q[x]=i;x^=((x<<1)&255)^((x&128)?27:0);} p[255]=p[0];
    for(let i=0;i<256;i++){const inv=i?p[(255-q[i])%255]:0;let s=inv;for(let k=1;k<5;k++)s^=((inv<<k)|(inv>>(8-k)))&255;S[i]=(s^99)&255;Si[S[i]]=i;} })();
  const xt = a => ((a<<1)&255)^((a&128)?27:0);
  const mul = (a,b)=>{let r=0;while(b){if(b&1)r^=a;a=xt(a);b>>=1;}return r;};
  function expandKey(key){ const Nk=key.length/4,Nr=Nk+6,w=new Uint8Array(16*(Nr+1)); w.set(key); let rcon=1;
    for(let i=key.length;i<w.length;i+=4){ let t=[w[i-4],w[i-3],w[i-2],w[i-1]];
      if(i%key.length===0){ t=[S[t[1]]^rcon,S[t[2]],S[t[3]],S[t[0]]]; rcon=xt(rcon); }
      else if(Nk>6&&i%key.length===16){ t=[S[t[0]],S[t[1]],S[t[2]],S[t[3]]]; }
      for(let j=0;j<4;j++) w[i+j]=w[i-key.length+j]^t[j]; } return {w,Nr}; }
  function aesBlock(block,ek,dec){ const {w,Nr}=ek,s=new Uint8Array(16);
    for(let i=0;i<16;i++) s[i]=block[i]^w[(dec?Nr*16:0)+i];
    for(let round=1;round<Nr;round++){ const rk=dec?(Nr-round)*16:round*16;
      if(!dec){ for(let i=0;i<16;i++)s[i]=S[s[i]];
        let t=new Uint8Array(s); for(let r=0;r<4;r++)for(let c=0;c<4;c++)s[c*4+r]=t[((c+r)%4)*4+r];
        for(let c=0;c<4;c++){const a=[...s.subarray(c*4,c*4+4)];s[c*4]=mul(a[0],2)^mul(a[1],3)^a[2]^a[3];s[c*4+1]=a[0]^mul(a[1],2)^mul(a[2],3)^a[3];s[c*4+2]=a[0]^a[1]^mul(a[2],2)^mul(a[3],3);s[c*4+3]=mul(a[0],3)^a[1]^a[2]^mul(a[3],2);} }
      else { let t=new Uint8Array(s); for(let r=0;r<4;r++)for(let c=0;c<4;c++)s[c*4+r]=t[((c-r+4)%4)*4+r];
        for(let i=0;i<16;i++)s[i]=Si[s[i]]; }
      for(let i=0;i<16;i++)s[i]^=w[rk+i];
      if(dec){ for(let c=0;c<4;c++){const o=[...s.subarray(c*4,c*4+4)];
        s[c*4]=mul(o[0],14)^mul(o[1],11)^mul(o[2],13)^mul(o[3],9);
        s[c*4+1]=mul(o[0],9)^mul(o[1],14)^mul(o[2],11)^mul(o[3],13);
        s[c*4+2]=mul(o[0],13)^mul(o[1],9)^mul(o[2],14)^mul(o[3],11);
        s[c*4+3]=mul(o[0],11)^mul(o[1],13)^mul(o[2],9)^mul(o[3],14);} } }
    if(!dec){ for(let i=0;i<16;i++)s[i]=S[s[i]];
      let t=new Uint8Array(s); for(let r=0;r<4;r++)for(let c=0;c<4;c++)s[c*4+r]=t[((c+r)%4)*4+r]; }
    else { let t=new Uint8Array(s); for(let r=0;r<4;r++)for(let c=0;c<4;c++)s[c*4+r]=t[((c-r+4)%4)*4+r];
      for(let i=0;i<16;i++)s[i]=Si[s[i]]; }
    for(let i=0;i<16;i++)s[i]^=w[(dec?0:Nr*16)+i]; return s; }
  function aesEcb(data,keyAscii,dec){ const w=expandKey(keyAscii); if(![16,24,32].includes(keyAscii.length))throw new Error('aes key len');
    if(!dec){ const pad=16-(data.length%16), inp=new Uint8Array(data.length+pad);
      inp.set(data); inp.fill(pad,data.length); const out=new Uint8Array(inp.length);
      for(let i=0;i<inp.length;i+=16) out.set(aesBlock(inp.subarray(i,i+16),w,false),i); return out; }
    if(data.length%16) throw new Error('ecb length'); const out=new Uint8Array(data.length);
    for(let i=0;i<data.length;i+=16) out.set(aesBlock(data.subarray(i,i+16),w,true),i);
    const pad=out[out.length-1]; if(pad<1||pad>16) throw new Error('ecb pad');
    return out.subarray(0,out.length-pad); }

  // ---- MD5 ----
  function md5hex(str){ const msg=te.encode(str); const K=[],Sh=[7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21];
    for(let i=0;i<64;i++)K[i]=Math.floor(Math.abs(Math.sin(i+1))*4294967296);
    const len=msg.length, total=Math.floor((len+9+63)/64)*64, buf=new Uint8Array(total);
    buf.set(msg); buf[len]=128; const dv=new DataView(buf.buffer);
    dv.setUint32(total-8,(len*8)>>>0,true); dv.setUint32(total-4,Math.floor(len/536870912),true);
    let a0=0x67452301,b0=0xefcdab89,c0=0x98badcfe,d0=0x10325476;
    const rot=(x,c)=>(x<<c)|(x>>>(32-c));
    for(let off=0;off<total;off+=64){ const M=[]; for(let i=0;i<16;i++)M[i]=dv.getUint32(off+i*4,true);
      let A=a0,B=b0,C=c0,D=d0;
      for(let i=0;i<64;i++){ let F,g;
        if(i<16){F=(B&C)|(~B&D);g=i;} else if(i<32){F=(D&B)|(~D&C);g=(5*i+1)%16;}
        else if(i<48){F=B^C^D;g=(3*i+5)%16;} else {F=C^(B|~D);g=(7*i)%16;}
        F=(F+A+K[i]+M[g])>>>0; A=D;D=C;C=B; B=(B+rot(F,Sh[i]))>>>0; }
      a0=(a0+A)>>>0;b0=(b0+B)>>>0;c0=(c0+C)>>>0;d0=(d0+D)>>>0; }
    return [a0,b0,c0,d0].map(v=>[0,8,16,24].map(s=>((v>>>s)&255).toString(16).padStart(2,'0')).join('')).join(''); }
  const md5B64 = s => b64e(hexd(md5hex(s))); // base64(raw MD5 digest bytes), NOT base64(hex text)

  // ---- RSA PKCS#1 v1.5 encrypt from SPKI base64 (BigInt modexp) ----
  function parseSpki(der){ let i=0; const rd=()=>{ if(der[i++]!==0x30)throw new Error('spki seq'); let l=der[i++];
      if(l&128){const n=l&127;l=0;for(let k=0;k<n;k++)l=(l<<8)|der[i++];} return l; };
    rd(); // outer seq
    // algorithm seq: skip
    if(der[i]!==0x30)throw new Error('spki alg'); i++; let l=der[i++];
    if(l&128){const n=l&127;l=0;for(let k=0;k<n;k++)l=(l<<8)|der[i++];} i+=l;
    if(der[i++]!==0x03)throw new Error('spki bitstring'); l=der[i++];
    if(l&128){const n=l&127;l=0;for(let k=0;k<n;k++)l=(l<<8)|der[i++];} i++; // unused bits
    rd(); const rdInt=()=>{ if(der[i++]!==0x02)throw new Error('spki int'); let n=der[i++];
      if(n&128){const m=n&127;n=0;for(let k=0;k<m;k++)n=(n<<8)|der[i++];}
      let v=0n; for(let k=0;k<n;k++)v=(v<<8n)|BigInt(der[i++]); return {v,bytes:n}; };
    const mod=rdInt(), exp=rdInt(); return {n:mod.v,e:exp.v,k:mod.bytes-(der[0]===0?0:0)}; }
  function rsaEncrypt(data,pubB64){ const {n,e}=parseSpki(b64d(pubB64));
    let k=0; { let t=n; while(t>0n){k++;t>>=8n;} }
    const out=new Uint8Array(Math.ceil(data.length/(k-11))*k); let oo=0;
    for(let off=0;off<data.length;off+=k-11){ const chunk=data.subarray(off,Math.min(off+k-11,data.length));
      const em=new Uint8Array(k); em[0]=0; em[1]=2;
      const ps=k-chunk.length-3; const rnd=new Uint8Array(ps);
      (globalThis.crypto||require('crypto').webcrypto).getRandomValues(rnd);
      for(let j=0;j<ps;j++){ if(rnd[j]===0)rnd[j]=1; em[2+j]=rnd[j]; }
      em[2+ps]=0; em.set(chunk,3+ps);
      let m=0n; for(const b of em)m=(m<<8n)|BigInt(b);
      let r=1n,base=m%n,ex=e; while(ex>0n){ if(ex&1n)r=(r*base)%n; base=(base*base)%n; ex>>=1n; }
      for(let j=k-1;j>=0;j--){ out[oo+j]=Number(r&255n); r>>=8n; } oo+=k; }
    return out; }

  // ---- con_notify signaling (mirrors Android RobotLink) ----
  async function gcmDecrypt(data1,keyBytes){ const raw=b64d(data1);
    if(raw.length<29)throw new Error('short gcm');
    const nonce=raw.subarray(raw.length-28,raw.length-16);
    const ctTag=new Uint8Array(raw.length-12);
    ctTag.set(raw.subarray(0,raw.length-28)); ctTag.set(raw.subarray(raw.length-16),raw.length-28);
    const subtle=(globalThis.crypto||require('crypto').webcrypto).subtle;
    const key=await subtle.importKey('raw',keyBytes,{name:'AES-GCM'},false,['decrypt']);
    return td.decode(await subtle.decrypt({name:'AES-GCM',iv:nonce,tagLength:128},key,ctTag)); }
  const conIngPath = plain => { const tail=plain.slice(-10); let d='';
    for(let i=0;i<5;i++){const ch=tail[i*2+1]; if(ch<'A'||ch>'J')throw new Error('bad path tail'); d+=ch.charCodeAt(0)-65;}
    return 'con_ing_'+d; };
  async function signal(ip,offerJson,aesKeyHex,fetchFn){
    const F=fetchFn||fetch;
    const post=async(url,body)=>{ const r=await F(url,{method:'POST',headers:{'Content-Type':'application/json'},body:body||undefined});
      const t=await r.text(); if(!r.ok)throw new Error('HTTP '+r.status+' '+t.slice(0,120)); return t.trim(); };
    const resp=await post('http://'+ip+':9991/con_notify');
    let inner; try{inner=td.decode(b64d(resp));}catch(e){inner=resp;}
    const j=JSON.parse(inner), data1=j.data1, data2=j.data2==null?'1':String(j.data2);
    if(!data1)throw new Error('con_notify no data1');
    let plain;
    if(data2==='1')plain=data1;
    else if(data2==='2'){ // fw<1.1.15: static key built into official app / open-source drivers, handled automatically
      throw new Error('data2=2 static key redacted in public copy'); // REDACTED
      plain=await gcmDecrypt(data1,key); }
    else if(data2==='3'){ if(!aesKeyHex||!aesKeyHex.trim())throw new Error('data2=3 per-device AES key required (32 hex dev.key, stays in this page)');
      const key=hexd(aesKeyHex); if(key.length!==16)throw new Error('AES key must be 16 bytes / 32 hex');
      plain=await gcmDecrypt(data1,key); }
    else throw new Error('unsupported data2='+data2);
    const path=conIngPath(plain), pub=plain.slice(10,-10);
    const session=[...crypto.getRandomValues(new Uint8Array(16))].map(b=>b.toString(16).padStart(2,'0')).join('');
    const sk=te.encode(session);
    const encOffer=b64e(aesEcb(te.encode(offerJson),sk,false));
    const encKey=b64e(rsaEncrypt(sk,pub));
    const ans=await post('http://'+ip+':9991/'+path,JSON.stringify({data1:encOffer,data2:encKey}));
    let ansJson; try{ansJson=td.decode(aesEcb(b64d(ans),sk,true));}catch(e){ansJson=ans;}
    const sdp=JSON.parse(ansJson).sdp;
    if(!sdp)throw new Error('empty SDP answer');
    if(sdp==='reject')throw new Error('robot busy: close official Unitree app, wait 20s, retry');
    return {answerSdp:sdp,data2,path}; }

  // ---- SDP munging for Go2 KVS WebRTC (v2.4 ICE fix) ----
  // Offer: strip transport-cc (KVS REMB-only; transport-cc kills video ~5s),
  // keep sha-256 fingerprint only (extra fingerprints -> newer SCTP the
  // robot picks but clients may not support), rewrite mDNS .local host
  // candidates to the phone LAN IP (robot cannot resolve mDNS names).
  function mungeOffer(sdp,localIp){
    return sdp.split(/\r?\n/).filter(l=>
      !/transport-cc/.test(l) &&
      !(/^a=fingerprint:/.test(l) && !/^a=fingerprint:sha-256 /.test(l))
    ).map(l=>{
      if(localIp && /^a=candidate:/.test(l))
        l=l.replace(/ (\S+\.local) /, ' '+localIp+' ');
      return l;
    }).join('\r\n')+'\r\n';
  }
  // Answer: clone each host candidate with the signaling IP added, in case
  // the robot advertises its AP/other-interface address in STA mode.
  function mungeAnswer(sdp,robotIp){
    if(!robotIp) return sdp;
    const out=[];
    for(const l of sdp.split(/\r?\n/)){
      out.push(l);
      const m=l.match(/^a=candidate:(\S+) (\d+) (\S+) (\d+) (\S+) (\d+) typ host/);
      if(m && m[5]!==robotIp)
        out.push(l.replace(' '+m[5]+' ',' '+robotIp+' ')
                  .replace(/^a=candidate:\S+/,'a=candidate:'+m[1]+'x'));
    }
    return out.join('\r\n');
  }
  function candidateSummary(sdp){
    const seen=new Set(),out=[];
    for(const l of sdp.split(/\r?\n/)){
      const m=l.match(/^a=candidate:\S+ \d+ (\S+) \d+ (\S+) (\d+) typ (\S+)/);
      if(m){const k=m[1]+' '+m[2]+':'+m[3]+' '+m[4]; if(!seen.has(k)){seen.add(k);out.push(k);}}
    }
    return out.join(', ')||'none';
  }
  return {b64e,b64d,hexd,hexe,aesEcb,md5hex,md5B64,rsaEncrypt,parseSpki,gcmDecrypt,conIngPath,signal,mungeOffer,mungeAnswer,candidateSummary};
})();
if (typeof module!=='undefined') module.exports=XGCrypto;
