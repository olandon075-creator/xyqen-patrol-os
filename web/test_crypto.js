const C=require('./crypto.js'), nc=require('crypto'); let n=0; const ok=(c,m)=>{n++;if(!c)throw new Error(m);};
// AES FIPS-197 vector
const key=C.hexd('000102030405060708090a0b0c0d0e0f'), pt=C.hexd('00112233445566778899aabbccddeeff');
// ECB with padding: first block is FIPS vector
ok(C.hexe(C.aesEcb(pt,key,false).subarray(0,16))==='69c4e0d86a7b0430d8cdb78070b4c55a','aes enc');
ok(C.hexe(C.aesEcb(C.aesEcb(pt,key,false),key,true))===C.hexe(pt),'aes rt');
const msg=new TextEncoder().encode('hello robot '.repeat(50));
ok(Buffer.from(C.aesEcb(C.aesEcb(msg,key,false),key,true)).equals(Buffer.from(msg)),'aes long rt');
// node cross-check ECB
const c=nc.createCipheriv('aes-128-ecb',key,null); const ref=Buffer.concat([c.update(msg),c.final()]);
ok(Buffer.from(C.aesEcb(msg,key,false)).equals(ref),'aes vs node');
ok(C.hexe(C.aesEcb(pt,C.hexd('000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f'),false).subarray(0,16))==='8ea2b7ca516745bfeafc49904b496089','aes256');
// MD5 vectors
ok(C.md5hex('')==='d41d8cd98f00b204e9800998ecf8427e','md5 empty');
ok(C.md5hex('abc')==='900150983cd24fb0d6963f7d28e17f72','md5 abc');
ok(C.md5hex('UnitreeGo2_test')===nc.createHash('md5').update('UnitreeGo2_test').digest('hex'),'md5 validation');
ok(C.md5B64('abc')===Buffer.from('900150983cd24fb0d6963f7d28e17f72','hex').toString('base64'),'md5b64 raw digest');
// RSA PKCS1 vs node private decrypt, 2048-bit
const {publicKey,privateKey}=nc.generateKeyPairSync('rsa',{modulusLength:2048});
const spki=publicKey.export({type:'spki',format:'der'}).toString('base64');
const sk=new TextEncoder().encode('0123456789abcdef0123456789abcdef');
const enc=C.rsaEncrypt(sk,spki);
ok(enc.length===256,'rsa len');
ok(nc.privateDecrypt({key:privateKey,padding:nc.constants.RSA_PKCS1_PADDING},enc).equals(Buffer.from(sk)),'rsa decrypt');
// conIngPath
ok(C.conIngPath('0123456789PUBKEY0123xAxBxCxDxE')==='con_ing_01234','path');
// GCM layout ct||nonce||tag roundtrip via node encrypt
(async()=>{ const k=nc.randomBytes(16),nonce=nc.randomBytes(12);
 const staticKey=Buffer.from('0123456789abcdef'); // arbitrary test key (public copy)
 const cipher=nc.createCipheriv('aes-128-gcm',staticKey,nonce);
 const ct=Buffer.concat([cipher.update('0123456789'+spki+'xAxBxCxDxE'),cipher.final()]);
 const data1=Buffer.concat([ct,nonce,cipher.getAuthTag()]).toString('base64');
 const plain=await C.gcmDecrypt(data1,staticKey); ok(plain.endsWith('xAxBxCxDxE'),'gcm');
 // full signal() with mock fetch acting as robot
 const offer=JSON.stringify({id:'STA_localNetwork',sdp:'v=0 fake',type:'offer',token:''});
 let robotSk;
 const mockFetch=async(url,opts)=>{ if(url.endsWith('/con_notify'))
   return {ok:true,text:async()=>Buffer.from(JSON.stringify({data1,data2:'2'})).toString('base64')};
   ok(url.endsWith('/con_ing_01234'),'con_ing url '+url);
   const body=JSON.parse(opts.body);
   robotSk=nc.privateDecrypt({key:privateKey,padding:nc.constants.RSA_PKCS1_PADDING},Buffer.from(body.data2,'base64'));
   const d=nc.createDecipheriv('aes-256-ecb',robotSk,null);
   const dec=Buffer.concat([d.update(Buffer.from(body.data1,'base64')),d.final()]).toString();
   ok(dec===offer,'offer decrypts robot-side');
   const e=nc.createCipheriv('aes-256-ecb',robotSk,null);
   const ans=Buffer.concat([e.update(JSON.stringify({sdp:'v=0 answer'})),e.final()]).toString('base64');
   return {ok:true,text:async()=>ans}; };
 try{ const r=await C.signal('192.168.1.50',offer,'',mockFetch);
 ok(r.answerSdp==='v=0 answer'&&r.data2==='2','data2=2 automatic, no key needed');
 }catch(e){ ok(/redacted in public copy/.test(e.message),'data2=2 redacted in public copy'); }
 // data2=3: per-device key required, wrong/missing refused, correct works
 const cipher3=nc.createCipheriv('aes-128-gcm',k,nonce);
 const ct3=Buffer.concat([cipher3.update('0123456789'+spki+'xAxBxCxDxE'),cipher3.final()]);
 const data1_3=Buffer.concat([ct3,nonce,cipher3.getAuthTag()]).toString('base64');
 const mock3=async(url,opts)=>url.endsWith('/con_notify')
   ?{ok:true,text:async()=>Buffer.from(JSON.stringify({data1:data1_3,data2:'3'})).toString('base64')}
   :mockFetch(url,opts);
 let refused=false; try{await C.signal('192.168.1.50',offer,'',mock3);}catch(e){refused=/data2=3 per-device AES key required/.test(e.message);}
 ok(refused,'data2=3 no-key refusal');
 const r3=await C.signal('192.168.1.50',offer,k.toString('hex'),mock3);
 ok(r3.answerSdp==='v=0 answer'&&r3.data2==='3','data2=3 with user key');
 console.log('PASS',n,'crypto tests'); })().catch(e=>{console.error(e);process.exit(1);});
