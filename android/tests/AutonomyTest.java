package com.xyqen.patrol;
import java.util.*;
/** Sim scenarios for Autonomy.java. Compile+run with javac/java. */
public class AutonomyTest {
    static int n; static void ok(boolean c,String m){ if(!c) throw new AssertionError(m); n++; }
    static Autonomy.Perception base(){
        Autonomy.Perception p=new Autonomy.Perception();
        p.mock=true;p.validated=true;p.obstacleKnown=true;p.battery=90;
        p.lidarAgeMs=50L;p.nearestObstacleM=9.0;p.heartbeatAgeMs=100L;
        p.supervisorPresent=true;p.armed=true;p.nowMs=1000;return p;
    }
    public static void main(String[] a){
        // Explore sim: integrate pose, stays in geofence, visits places.
        Autonomy auto=new Autonomy(); Autonomy.Perception p=base();
        ok(auto.start("explore",p).say.contains("curiosity"),"explore voice");
        double minObs=99;
        for(int i=0;i<600;i++){
            p.nearestObstacleM=Math.hypot(2-p.x,1-p.y)-0.4;
            p.obstacleBearing=Math.atan2(1-p.y,2-p.x);
            Autonomy.Decision d=auto.step(p);
            ok(Math.abs(d.vx)<=0.6&&Math.abs(d.vy)<=0.6&&Math.abs(d.vz)<=0.8,"caps");
            ok(d.sport==null||Arrays.asList(1001,1003,1004,1009).contains(d.sport),"sport allowlist");
            ok(d.nonviolent,"nonviolent");
            double c=Math.cos(p.heading),s=Math.sin(p.heading);
            p.x+=(d.vx*c-d.vy*s)*0.2;p.y+=(d.vx*s+d.vy*c)*0.2;p.heading+=d.vz*0.2;
            minObs=Math.min(minObs,Math.hypot(2-p.x,1-p.y)-0.4);
        }
        ok(auto.visitedCount()>=5,"visited "+auto.visitedCount());
        ok(Math.hypot(p.x,p.y)<=5.01,"geofence");
        ok(minObs>0,"no obstacle contact "+minObs);
        // Nonviolence: person approaches -> yield/retreat, no contact/chase.
        Autonomy a2=new Autonomy(); Autonomy.Perception p2=base();
        a2.start("explore",p2);
        double px=3,minP=99; boolean yield=false,retreat=false;
        for(int i=0;i<40;i++){
            p2.personM=Math.abs(px-p2.x);p2.personBearing=0;
            Autonomy.Decision d=a2.step(p2);
            yield|=d.state.equals("yield");retreat|=d.state.equals("retreat");
            double c=Math.cos(p2.heading),s=Math.sin(p2.heading);
            p2.x+=(d.vx*c-d.vy*s)*0.2;p2.y+=(d.vx*s+d.vy*c)*0.2;p2.heading+=d.vz*0.2;
            px-=0.5*0.2;minP=Math.min(minP,Math.abs(px-p2.x));
        }
        ok(yield&&retreat,"yield+retreat");ok(minP>0.35,"no person contact "+minP);
        // Animal yield radius, stop-bubble, stale lidar, battery, weather.
        Autonomy a3=new Autonomy();Autonomy.Perception p3=base();
        a3.start("patrol",p3);p3.animalM=2.2;
        ok(a3.step(p3).state.equals("yield"),"animal yield");
        p3.animalM=null;p3.nearestObstacleM=0.4;
        ok(a3.step(p3).action.equals("avoid"),"stop-bubble");
        p3.nearestObstacleM=9.0;p3.lidarAgeMs=900L;
        ok(a3.step(p3).action.equals("stop"),"stale lidar stop");
        p3.lidarAgeMs=50L;p3.battery=24;p3.x=2;
        ok(a3.step(p3).action.equals("return"),"battery return");
        p3.battery=90;p3.rain=true;
        ok(a3.step(p3).action.equals("return"),"rain return");
        // Perimeter observe, no approach.
        Autonomy a4=new Autonomy();Autonomy.Perception p4=base();
        a4.start("perimeter",p4);p4.motionDetected=true;p4.personM=4.0;
        Autonomy.Decision d4=a4.step(p4);
        ok(d4.action.equals("observe")&&d4.alert&&d4.vx==0,"perimeter observe");
        // Heartbeat loss + gates.
        Autonomy a5=new Autonomy();Autonomy.Perception p5=base();
        a5.start("explore",p5);p5.heartbeatAgeMs=20000L;
        ok(a5.step(p5).action.equals("stop")&&!a5.running(),"heartbeat stop");
        Autonomy.Perception real=base();real.mock=false;real.obstacleKnown=false;
        ok(new Autonomy().gateBlock(real).contains("LiDAR"),"real LiDAR gate");
        real.obstacleKnown=true;
        ok(new Autonomy().gateBlock(real)==null,"real gates pass ARMED+LiDAR");
        real.armed=false;
        ok(new Autonomy().gateBlock(real).contains("DISARMED"),"real needs ARMED");
        real.armed=true;real.supervisorPresent=false;
        ok(new Autonomy().gateBlock(real)!=null,"real needs supervisor/Twin");
        real.twinConnected=true;
        ok(new Autonomy().gateBlock(real)==null,"Twin relay = supervisor");
        // DISARM / link loss / time limit stop real explore instantly.
        Autonomy a6=new Autonomy();Autonomy.Perception p6=base();
        p6.mock=false;p6.obstacleKnown=true;
        a6.start("explore",p6);p6.armed=false;p6.nowMs=2000;
        ok(a6.step(p6).reason.contains("DISARMED")&&!a6.running(),"disarm stops");
        p6.armed=true;a6.start("explore",p6);p6.validated=false;
        ok(a6.step(p6).reason.contains("link lost")&&!a6.running(),"link loss stops");
        p6.validated=true;p6.nowMs=1000;p6.maxRunMs=60000;
        a6.start("explore",p6);p6.nowMs=1000+61000;
        ok(a6.step(p6).state.equals("timeout")&&!a6.running(),"time limit stops");
        // Sector-only perception derives nearest + occupancy learning.
        Autonomy a7=new Autonomy();Autonomy.Perception p7=base();
        p7.mock=false;p7.obstacleKnown=true;p7.nearestObstacleM=null;
        Double[] sec=new Double[16];
        java.util.Arrays.fill(sec,4.0);sec[0]=0.5;
        p7.sectorRangesM=sec;
        a7.start("explore",p7);
        ok(a7.step(p7).action.equals("avoid"),"sector stop-bubble avoid");
        ok(a7.grid.stats()[0]>0,"sector occupancy learning");
        ok(Autonomy.violentIntent("chase him"),"violent chase");
        ok(!Autonomy.violentIntent("patrol the yard"),"patrol ok");
        System.out.println("autonomy java tests PASS "+n);
    }
}
