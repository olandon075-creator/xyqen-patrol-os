// Drive governor: ARM/DISARM toggle + caps. Pure logic, unit-tested.
// v3.0: ARM replaces the dead-man switch. Motion only when ARMED +
// validated + not e-stopped. DISARM / e-stop / link loss disarm instantly.
'use strict';
const XGGovernor = (() => {
  const CAP_XY = 0.6, CAP_Z = 0.8;
  const clamp = (v, c) => Math.max(-c, Math.min(c, Number(v) || 0));
  function create() {
    let armed = false, validated = false, estopped = false;
    let speedCap = CAP_XY; // user speed slider, down-only from CAP_XY
    return {
      setValidated(v) { validated = !!v; if (!v) armed = false; },
      // ARM requires a validated link and a clear e-stop. Returns armed.
      arm() { if (validated && !estopped) armed = true; return armed; },
      disarm() { armed = false; return armed; },
      toggleArm() { return armed ? (armed = false) : this.arm(); },
      estop() { estopped = true; armed = false; },
      resetEstop() { estopped = false; }, // stays disarmed; re-ARM to drive
      // Speed slider: 0.05..CAP_XY m/s linear; turn scales proportionally.
      setSpeedCap(v) {
        const n = Number(v);
        speedCap = isFinite(n) ? Math.max(0.05, Math.min(CAP_XY, n)) : CAP_XY;
        return speedCap;
      },
      get state() { return { armed, validated, estopped, speedCap,
        canDrive: armed && validated && !estopped }; },
      // Returns capped {x,y,z} or null if drive not permitted.
      move(x, y, z) {
        if (!(armed && validated && !estopped)) return null;
        const wz = CAP_Z * (speedCap / CAP_XY);
        return { x: clamp(x, speedCap), y: clamp(y, speedCap), z: clamp(z, wz) };
      },
    };
  }
  return { create, CAP_XY, CAP_Z, clamp };
})();
if (typeof module !== 'undefined') module.exports = XGGovernor;
