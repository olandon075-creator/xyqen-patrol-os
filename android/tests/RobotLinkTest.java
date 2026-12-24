import com.xyqen.patrol.RobotLink;import java.security.*;import java.util.*;
public class RobotLinkTest{static int n;static void c(boolean b,String m){if(!b)throw new AssertionError(m);n++;}
public static void main(String[]a)throws Exception{
 c(RobotLink.conIngPath("0123456789ABCDEaAbBcCdDeE").equals("con_ing_01234"),"path");
 c(RobotLink.md5B64("abc").equals("kAFQmDzST7DWlj99KOF/cg=="),"md5 raw digest b64");
 byte[]key=RobotLink.hex("000102030405060708090a0b0c0d0e0f");c(key.length==16,"hex");
 // GCM roundtrip in robot layout ct||nonce||tag
 javax.crypto.Cipher ci=javax.crypto.Cipher.getInstance("AES/GCM/NoPadding");
 byte[]nonce=new byte[12];new SecureRandom().nextBytes(nonce);
 ci.init(javax.crypto.Cipher.ENCRYPT_MODE,new javax.crypto.spec.SecretKeySpec(key,"AES"),new javax.crypto.spec.GCMParameterSpec(128,nonce));
 byte[]ctTag=ci.doFinal("hello-robot".getBytes("UTF-8"));
 byte[]raw=new byte[ctTag.length+12];System.arraycopy(ctTag,0,raw,0,ctTag.length-16);
 System.arraycopy(nonce,0,raw,ctTag.length-16,12);System.arraycopy(ctTag,ctTag.length-16,raw,ctTag.length-4,16);
 c(RobotLink.gcmDecrypt(RobotLink.b64(raw),key).equals("hello-robot"),"gcm");
 KeyPair kp=KeyPairGenerator.getInstance("RSA").genKeyPair();
 String pub=RobotLink.b64(kp.getPublic().getEncoded());
 byte[]enc=RobotLink.rsaEncrypt("sessionkey".getBytes("UTF-8"),pub);c(enc.length==256,"rsa");
 byte[]sk="0123456789abcdef0123456789abcdef".getBytes("UTF-8");
 byte[]e=RobotLink.aesEcb("offer".getBytes("UTF-8"),sk,javax.crypto.Cipher.ENCRYPT_MODE);
 c(new String(RobotLink.aesEcb(e,sk,javax.crypto.Cipher.DECRYPT_MODE),"UTF-8").equals("offer"),"ecb");
 System.out.println("RobotLinkTest PASS "+n);}}
