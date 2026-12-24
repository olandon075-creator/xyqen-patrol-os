import com.xyqen.patrol.Perception;

/** v3.0 sectors + night vision + voxel decode checks.
 *  Run: javac -cp android.jar -d /tmp/pt app/src/main/java/com/xyqen/patrol/Perception.java tests/PerceptionTest.java
 *       java -cp /tmp/pt:android.jar PerceptionTest */
public class PerceptionTest {
    static int n;
    static void ok(boolean c, String m) {
        if (!c) throw new AssertionError(m);
        n++;
    }
    public static void main(String[] a) {
        Perception.PointCloud c = new Perception.PointCloud();
        c.addPoints(new float[]{1,0,0.5f, 0,2,0.5f, -3,0,0.5f,
                0.1f,0,0.5f, 5,0,3f}, true, false);
        Double[] sec = c.sectors(4, 0.1, 1.5, 0.25);
        ok(sec[0] == 1.0 && sec[1] == 2.0 && sec[2] == 3.0 && sec[3] == null,
           "sectors nearest per quadrant, null=unknown");
        ok(c.sectors().length == 16, "sectors default 16");

        Perception.NightVision nv = Perception.nightVision("auto", 1.6, 30.0);
        ok(nv.active && nv.filter.contains("brightness(1.84)")
           && nv.filter.contains("hue-rotate"), "night auto dark on");
        ok(!Perception.nightVision("auto", 1.6, 200.0).active,
           "night auto bright off");
        ok(!Perception.nightVision("auto", 1.6, null).active,
           "night auto unknown luma off");
        ok(Perception.nightVision("on", 99, 255.0).gain == 3.0,
           "night gain clamped");
        ok(!Perception.nightVision("off", 1.6, 0.0).active
           && Perception.nightVision("off", 1.6, 0.0).filter.equals("none"),
           "night off");
        ok(Perception.meanLuma(new int[]{0, 100, 200}) == 100.0, "mean luma");

        // Voxel grid decode: one set bit at x=0,y=0,z=0 + origin offset.
        byte[] grid = new byte[0x800];
        grid[0] = (byte) 0x80;
        Perception.VoxelFrame f = Perception.parseVoxelMapCompressed(
                grid, grid.length, new double[]{-3.2, -3.2, 0}, 0.05);
        ok(f.points.length == 3 && Math.abs(f.points[0] + 3.2) < 1e-6,
           "voxel frame decode + origin");

        // v3.1 binary framing: [u16le len][2 reserved][JSON][LZ4 payload]
        {
            byte[] g2 = new byte[0x800]; g2[0] = (byte) 0x80; g2[5] = (byte) 0xff;
            // LZ4 literal-only block for g2 (2048 bytes)
            java.io.ByteArrayOutputStream comp = new java.io.ByteArrayOutputStream();
            comp.write(0xf0); int rem = g2.length - 15;
            while (rem >= 255) { comp.write(255); rem -= 255; }
            comp.write(rem); comp.write(g2, 0, g2.length);
            byte[] payload = comp.toByteArray();
            String hdr = "{\"type\":\"msg\",\"topic\":\"rt/utlidar/voxel_map_compressed\","
                + "\"data\":{\"origin\":[-3.2,-3.2,-0.5],\"resolution\":0.05,"
                + "\"src_size\":" + g2.length + "}}";
            byte[] hb = hdr.getBytes(java.nio.charset.StandardCharsets.UTF_8);
            byte[] frame = new byte[4 + hb.length + payload.length];
            frame[0] = (byte) (hb.length & 0xff); frame[1] = (byte) (hb.length >> 8);
            System.arraycopy(hb, 0, frame, 4, hb.length);
            System.arraycopy(payload, 0, frame, 4 + hb.length, payload.length);
            Perception.VoxelFrame bf = Perception.parseBinaryLidarFrame(frame);
            ok(bf.points.length == 27, "binary voxel frame decodes 9 points");
            ok("rt/utlidar/voxel_map_compressed".equals(bf.topic),
               "binary topic carried");
            ok(Math.abs(bf.points[0] + 3.2) < 1e-6, "binary origin applied");
            // Air SLAM variant
            String sh = "{\"topic\":\"rt/mapping/grid_map\",\"data\":"
                + "{\"xmin\":1,\"ymin\":-2,\"zmin\":0}}";
            byte[] shb = sh.getBytes(java.nio.charset.StandardCharsets.UTF_8);
            byte[] sp = new byte[12];
            int[] mm = {500, 1000, 250, 0, 0, 0};
            for (int i = 0; i < 6; i++) {
                sp[i * 2] = (byte) (mm[i] & 0xff);
                sp[i * 2 + 1] = (byte) (mm[i] >> 8);
            }
            byte[] sf = new byte[4 + shb.length + sp.length];
            sf[0] = (byte) (shb.length & 0xff); sf[1] = (byte) (shb.length >> 8);
            System.arraycopy(shb, 0, sf, 4, shb.length);
            System.arraycopy(sp, 0, sf, 4 + shb.length, sp.length);
            Perception.VoxelFrame srf = Perception.parseBinaryLidarFrame(sf);
            ok(srf.points.length == 6 && Math.abs(srf.points[0] - 1.5) < 1e-6
               && Math.abs(srf.points[1] + 1) < 1e-6
               && Math.abs(srf.points[2] - 0.25) < 1e-6,
               "SLAM binary uint16 mm decodes");
            boolean threw = false;
            try { Perception.parseBinaryLidarFrame(new byte[]{9, 0, 0, 0, 1}); }
            catch (IllegalArgumentException e) { threw = true; }
            ok(threw, "bad header length throws");
        }
        System.out.println("PerceptionTest PASS " + n);
    }
}
