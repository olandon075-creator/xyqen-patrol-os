package com.xyqen.patrol;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.X509EncodedKeySpec;
import java.util.*;
import javax.crypto.*;
import javax.crypto.spec.*;
/** LAN signaling for Go2 WebRTC (clean-room from public protocol facts in
 * docs/research/webrtc-audit.md). No vendor code. data2=2 static handled automatically; data2=3 key user-entered only. */
public final class RobotLink {
  public static String b64(byte[] b){return Base64.getEncoder().encodeToString(b);}
  public static byte[] unb64(String s){return Base64.getDecoder().decode(s.trim());}
  public static byte[] hex(String s){s=s.trim().toLowerCase(Locale.US);if(s.length()%2==1)throw new IllegalArgumentException("odd hex");byte[]o=new byte[s.length()/2];for(int i=0;i<o.length;i++)o[i]=(byte)Integer.parseInt(s.substring(i*2,i*2+2),16);return o;}
  public static String md5B64(String s)throws Exception{return b64(MessageDigest.getInstance("MD5").digest(s.getBytes(StandardCharsets.UTF_8)));} // base64(raw MD5 digest), NOT base64(hex text) — robot validation
  /** GCM layout base64(ct||nonce12||tag16); Java wants ct||tag with nonce IV. */
  public static String gcmDecrypt(String data1,byte[] key)throws Exception{
    byte[] raw=unb64(data1); if(raw.length<29)throw new IllegalArgumentException("short gcm");
    byte[] nonce=Arrays.copyOfRange(raw,raw.length-28,raw.length-16);
    byte[] ctTag=new byte[raw.length-12]; System.arraycopy(raw,0,ctTag,0,raw.length-28);
    System.arraycopy(raw,raw.length-16,ctTag,raw.length-28,16);
    Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.DECRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,nonce));
    return new String(c.doFinal(ctTag),StandardCharsets.UTF_8);}
  public static String conIngPath(String plain){String tail=plain.substring(plain.length()-10);StringBuilder d=new StringBuilder();for(int i=0;i<5;i++){char ch=tail.charAt(i*2+1);if(ch<'A'||ch>'J')throw new IllegalArgumentException("bad path tail");d.append(ch-'A');}return "con_ing_"+d;}
  public static String rsaPubB64(String plain){return plain.substring(10,plain.length()-10);}
  public static byte[] rsaEncrypt(byte[] data,String pubB64)throws Exception{
    PublicKey k=KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(unb64(pubB64)));
    int keyBytes=((java.security.interfaces.RSAPublicKey)k).getModulus().bitLength()/8;
    Cipher c=Cipher.getInstance("RSA/ECB/PKCS1Padding");ByteArrayOutputStream out=new ByteArrayOutputStream();
    for(int off=0;off<data.length;off+=keyBytes-11){c.init(Cipher.ENCRYPT_MODE,k);out.write(c.doFinal(data,off,Math.min(keyBytes-11,data.length-off)));}
    return out.toByteArray();}
  public static byte[] aesEcb(byte[] data,byte[] keyAscii,int mode)throws Exception{
    Cipher c=Cipher.getInstance("AES/ECB/PKCS5Padding");c.init(mode,new SecretKeySpec(keyAscii,"AES"));return c.doFinal(data);}
  static String post(String url,String body)throws Exception{
    HttpURLConnection h=(HttpURLConnection)new URL(url).openConnection();
    h.setConnectTimeout(4000);h.setReadTimeout(8000);h.setRequestMethod("POST");
    h.setRequestProperty("Content-Type","application/json");
    if(body!=null){h.setDoOutput(true);try(OutputStream o=h.getOutputStream()){o.write(body.getBytes(StandardCharsets.UTF_8));}}
    int code=h.getResponseCode();InputStream in=code<400?h.getInputStream():h.getErrorStream();
    // InputStream.readAllBytes() only exists from Android 13; read by hand.
    ByteArrayOutputStream all=new ByteArrayOutputStream();byte[] chunk=new byte[4096];
    for(int n;(n=in.read(chunk))>0;)all.write(chunk,0,n);
    String r=new String(all.toByteArray(),StandardCharsets.UTF_8);
    if(code>=400)throw new IOException("HTTP "+code+" "+r.substring(0,Math.min(120,r.length())));
    return r;}
  static String jsonStr(String j,String k){String p="\""+k+"\"";int i=j.indexOf(p);if(i<0)return null;i=j.indexOf(':',i+p.length());if(i<0)return null;i++;while(i<j.length()&&Character.isWhitespace(j.charAt(i)))i++;
    if(j.charAt(i)=='"'){StringBuilder s=new StringBuilder();for(i++;i<j.length();i++){char ch=j.charAt(i);if(ch=='\\'&&i+1<j.length()){char n=j.charAt(++i);s.append(n=='n'?'\n':n=='t'?'\t':n=='r'?'\r':n);}else if(ch=='"')break;else s.append(ch);}return s.toString();}
    int e=i;while(e<j.length()&&",}] ".indexOf(j.charAt(e))<0)e++;return j.substring(i,e);}
  public static final class Result{public String answerSdp,data2,path;}
  /** Full signaling: con_notify -> decrypt -> con_ing offer -> answer. */
  public static Result signal(String ip,String offerJson,String aesKeyHex)throws Exception{
    String resp=post("http://"+ip+":9991/con_notify",null).trim();
    String inner; try{inner=new String(unb64(resp),StandardCharsets.UTF_8);}catch(Exception e){inner=resp;}
    String data1=jsonStr(inner,"data1"),data2=jsonStr(inner,"data2");
    if(data1==null)throw new IOException("con_notify no data1: "+inner.substring(0,Math.min(120,inner.length())));
    String plain;
    if(data2==null||data2.equals("1"))plain=data1;
    else if(data2.equals("2")){ // fw<1.1.15: static key built into official app / open-source drivers, automatic
      // The shared firmware key was removed from this public copy, so this path cannot work.
      throw new IOException("this robot's firmware (older than 1.1.15) needs a shared key that is not included in this build");}
    else if(data2.equals("3")){
      if(aesKeyHex==null||aesKeyHex.trim().isEmpty())
        throw new IOException("data2=3 per-device AES key required: paste 32-hex dev.key in Pair tab (fw>=1.1.15)");
      byte[] key=hex(aesKeyHex); if(key.length!=16)throw new IOException("AES key must be 16 bytes / 32 hex");
      plain=gcmDecrypt(data1,key);}
    else throw new IOException("unsupported data2="+data2);
    Result r=new Result();r.data2=data2==null?"1":data2;r.path=conIngPath(plain);
    String session=UUID.randomUUID().toString().replace("-","");
    byte[] sk=session.getBytes(StandardCharsets.UTF_8);
    String encOffer=b64(aesEcb(offerJson.getBytes(StandardCharsets.UTF_8),sk,Cipher.ENCRYPT_MODE));
    String encKey=b64(rsaEncrypt(sk,rsaPubB64(plain)));
    String body="{\"data1\":\""+encOffer+"\",\"data2\":\""+encKey+"\"}";
    String ans=post("http://"+ip+":9991/"+r.path,body).trim();
    byte[] dec; try{dec=aesEcb(unb64(ans),sk,Cipher.DECRYPT_MODE);}catch(Exception e){dec=ans.getBytes(StandardCharsets.UTF_8);}
    String ansJson=new String(dec,StandardCharsets.UTF_8);
    r.answerSdp=jsonStr(ansJson,"sdp");
    if(r.answerSdp==null||r.answerSdp.isEmpty())throw new IOException("empty SDP answer");
    if(r.answerSdp.equals("reject"))throw new IOException("robot busy: close official Unitree app, wait 20s, retry");
    return r;}
  /** Multicast discovery 231.1.1.1:10131 -> replies 10134. Returns ip or null. */
  public static String discover(int timeoutMs){
    try(MulticastSocket s=new MulticastSocket(10134)){
      s.setSoTimeout(timeoutMs);s.joinGroup(InetAddress.getByName("231.1.1.1"));
      byte[] q="{\"name\":\"unitree_dapengche\"}".getBytes(StandardCharsets.UTF_8);
      for(int i=0;i<3;i++)s.send(new DatagramPacket(q,q.length,InetAddress.getByName("231.1.1.1"),10131));
      byte[] buf=new byte[2048];DatagramPacket p=new DatagramPacket(buf,buf.length);s.receive(p);
      String j=new String(p.getData(),0,p.getLength(),StandardCharsets.UTF_8);
      String ip=jsonStr(j,"ip");return ip!=null?ip:p.getAddress().getHostAddress();
    }catch(Exception e){return null;}}
}
