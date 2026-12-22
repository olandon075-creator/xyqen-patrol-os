import com.xyqen.patrol.LidarMap;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;

/**
 * Desktop tests for LidarMap (pure Java mock point mapping).
 * Run: javac -d /tmp/lt app/src/main/java/com/xyqen/patrol/LidarMap.java tests/LidarTest.java
 *      java -cp /tmp/lt LidarTest
 */
public class LidarTest {
    private static int passed = 0;

    private static void check(boolean cond, String name) {
        if (!cond) throw new AssertionError("FAIL: " + name);
        passed++;
    }

    public static void main(String[] args) {
        long now = 1_000_000L;

        // --- mock frame: deterministic, labeled, sane size/range ---
        LidarMap.Frame a = LidarMap.mockFrame(now, 42L);
        LidarMap.Frame b = LidarMap.mockFrame(now, 42L);
        check(a.mock && b.mock, "mock flag set");
        check(a.points.size() == b.points.size() && a.points.size() > 2000,
                "deterministic size >2000: " + a.points.size());
        check(a.points.get(100).x == b.points.get(100).x, "deterministic points");
        LidarMap.Frame c = LidarMap.mockFrame(now, 43L);
        check(c.points.get(100).x != a.points.get(100).x
                || c.points.get(100).z != a.points.get(100).z, "seed changes cloud");
        boolean allFinite = true, inRoom = true;
        for (LidarMap.Point p : a.points) {
            allFinite &= p.finite();
            inRoom &= Math.abs(p.x) <= 4.05 && Math.abs(p.y) <= 4.05
                    && p.z >= 0 && p.z <= 2.5;
        }
        check(allFinite, "all mock points finite");
        check(inRoom, "all mock points inside room bounds");

        // --- sanitize: NaN/inf/null/absurd dropped, good kept ---
        List<LidarMap.Point> dirty = Arrays.asList(
                new LidarMap.Point(1, 0, 0.5),
                new LidarMap.Point(Double.NaN, 0, 0),
                new LidarMap.Point(0, Double.POSITIVE_INFINITY, 0),
                new LidarMap.Point(0, 0, Double.NEGATIVE_INFINITY),
                null,
                new LidarMap.Point(100, 0, 0));
        check(LidarMap.sanitize(dirty, 30).size() == 1, "sanitize drops bad");
        check(LidarMap.sanitize(null, 30).isEmpty(), "sanitize null");
        check(LidarMap.sanitize(dirty, 0).size() == 2, "sanitize no range cap");

        // --- voxel downsample ---
        List<LidarMap.Point> vox = LidarMap.voxelDownsample(a.points, LidarMap.VOXEL_M);
        check(!vox.isEmpty() && vox.size() < a.points.size(), "voxel reduces count");
        List<LidarMap.Point> same = Arrays.asList(
                new LidarMap.Point(0.01, 0.01, 0.01),
                new LidarMap.Point(0.02, 0.02, 0.02),
                new LidarMap.Point(0.03, 0.03, 0.03));
        List<LidarMap.Point> one = LidarMap.voxelDownsample(same, 0.10);
        check(one.size() == 1 && Math.abs(one.get(0).x - 0.02) < 1e-9, "voxel centroid");
        check(LidarMap.voxelDownsample(null, 0.1).isEmpty(), "voxel null");
        check(LidarMap.voxelDownsample(same, 0).isEmpty(), "voxel zero size");
        check(LidarMap.voxelDownsample(same, -1).isEmpty(), "voxel negative size");
        List<LidarMap.Point> finer = LidarMap.voxelDownsample(a.points, 0.05);
        check(finer.size() >= vox.size(), "finer voxel >= coarser");

        // --- occupancy: floor excluded, walls/obstacles included ---
        Map<String, Integer> occ = LidarMap.occupancy(vox, LidarMap.CELL_M);
        check(occ.size() > 50, "occupancy cells >50: " + occ.size());
        List<LidarMap.Point> floorOnly = Arrays.asList(
                new LidarMap.Point(0, 0, 0), new LidarMap.Point(1, 1, 0.05));
        check(LidarMap.occupancy(floorOnly, 0.25).isEmpty(), "floor not occupied");
        check(LidarMap.occupancy(null, 0.25).isEmpty(), "occupancy null");
        check(LidarMap.occupancy(vox, 0).isEmpty(), "occupancy zero cell");

        // --- freshness / warnings: stale+empty never all-clear ---
        check(LidarMap.freshness(a, now) == LidarMap.Freshness.FRESH, "fresh");
        check(LidarMap.freshness(a, now + 500) == LidarMap.Freshness.FRESH, "500ms edge fresh");
        check(LidarMap.freshness(a, now + 501) == LidarMap.Freshness.STALE, "501ms stale");
        check(LidarMap.freshness(a, now - 1) == LidarMap.Freshness.STALE, "future stamp stale");
        check(LidarMap.freshness(new LidarMap.Frame(new ArrayList<>(), now, true), now)
                == LidarMap.Freshness.EMPTY, "empty frame");
        check(LidarMap.freshness(null, now) == LidarMap.Freshness.NO_FRAME, "no frame");
        check(LidarMap.warning(LidarMap.Freshness.EMPTY).contains("false-clear"),
                "empty warning names false-clear");
        check(LidarMap.warning(LidarMap.Freshness.STALE).contains("STALE"), "stale warning");
        check(LidarMap.warning(LidarMap.Freshness.FRESH).contains("MOCK"),
                "fresh still labeled mock");

        // --- stats ---
        LidarMap.Stats st = LidarMap.stats(a, now);
        check(st.rawPoints == a.points.size(), "stats raw");
        check(st.voxelPoints == vox.size(), "stats voxel");
        check(st.occupiedCells == occ.size() && st.totalCells == 32 * 32, "stats cells");
        check(st.densityPerM2 > 0, "stats density");
        check(st.nearestM > 0 && st.nearestM < st.farthestM, "stats near<far");
        check(st.farthestM <= 5.7, "stats farthest in room diagonal");
        check(st.meanHeightM > 0 && st.meanHeightM < 2.5, "stats mean height");
        check(st.ageMs == 0 && st.freshness == LidarMap.Freshness.FRESH, "stats age/fresh");
        LidarMap.Stats empty = LidarMap.stats(
                new LidarMap.Frame(new ArrayList<>(), now, true), now);
        check(empty.rawPoints == 0 && empty.voxelPoints == 0
                && empty.freshness == LidarMap.Freshness.EMPTY, "stats empty safe");
        check(LidarMap.stats(null, now).freshness == LidarMap.Freshness.NO_FRAME,
                "stats null safe");
        check(LidarMap.statsLine(st, 7).contains("mock"), "stats line labels mock");
        check(LidarMap.statsLine(st, 7).contains("unmeasured"), "stats line rate unmeasured");

        // --- route / geofence overlays ---
        check(LidarMap.mockRoute().size() == 5, "route points");
        check(LidarMap.mockGeofence().size() == 5, "geofence points");
        LidarMap.Point r0 = LidarMap.mockRoute().get(0);
        LidarMap.Point r4 = LidarMap.mockRoute().get(4);
        check(r0.x == r4.x && r0.y == r4.y, "route closed loop");

        // --- projection ---
        double[] origin = LidarMap.project(new LidarMap.Point(0, 0, 0), 0, 0.9);
        check(origin[0] == 0 && origin[1] == 0 && origin[2] == 0, "project origin");
        double[] up = LidarMap.project(new LidarMap.Point(0, 0, 2), 0, 0);
        check(Math.abs(up[1] - 2) < 1e-9, "project height up at pitch 0");
        double[] top = LidarMap.project(new LidarMap.Point(3, 1, 0), 0, Math.PI / 2);
        check(Math.abs(top[0] - 1) < 1e-9 && Math.abs(top[1] + 3) < 1e-9,
                "top-down: screen x = y, forward = up");
        List<LidarMap.Point> sorted = LidarMap.sortedForDraw(
                Arrays.asList(new LidarMap.Point(1, 0, 0),
                        new LidarMap.Point(5, 0, 0),
                        new LidarMap.Point(-2, 0, 0)), 0, 0.5);
        check(sorted.get(0).x == 5 && sorted.get(2).x == -2, "draw order far first");
        check(LidarMap.sortedForDraw(null, 0, 0).isEmpty(), "sorted null safe");

        // --- clamps ---
        check(LidarMap.clampZoom(100) == 3.0 && LidarMap.clampZoom(0.01) == 0.4
                && LidarMap.clampZoom(1.5) == 1.5, "zoom clamp");
        check(LidarMap.clampZoom(Double.NaN) == 1.0, "zoom NaN");
        check(LidarMap.clampPitch(-1) == 0.05
                && LidarMap.clampPitch(99) == Math.PI / 2, "pitch clamp");
        check(LidarMap.clampPitch(Double.NaN) == 0.9, "pitch NaN");

        // --- export: labeled mock, vertex count matches ---
        String ply = LidarMap.exportMockPly(a);
        check(ply.contains("MOCK") && ply.contains("NOT real LiDAR"), "ply labeled mock");
        check(ply.contains("element vertex " + vox.size()), "ply vertex count");
        check(ply.startsWith("ply\n"), "ply header");
        check(LidarMap.exportMockPly(null).contains("element vertex 0"), "ply null safe");

        System.out.println("PASS " + passed + " checks");
    }
}
