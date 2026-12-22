// Drive governor: UNLOCK + dead-man + caps. Pure logic, unit-tested.
'use strict';
const XGGovernor = (() => {
  const CAP_XY = 0.6, CAP_Z = 0.8;
  const clamp = (v, c) => Math.max(-c, Math.min(c, Number(v) || 0));
  function create() {
    let unlocked = false, deadman = false, validated = false, estopped = false;
    return {
      setValidated(v) { validated = !!v; if (!v) { unlocked = false; deadman = false; } },
      unlock(word) { if (word === 'UNLOCK' && validated && !estopped) unlocked = true; return unlocked; },
      lock() { unlocked = false; deadman = false; },
      setDeadman(v) { deadman = !!v && unlocked && validated && !estopped; return deadman; },
      estop() { estopped = true; unlocked = false; deadman = false; },
      resetEstop() { estopped = false; },
      get state() { return { unlocked, deadman, validated, estopped,
        canDrive: unlocked && deadman && validated && !estopped }; },
      // Returns capped {x,y,z} or null if drive not permitted.
      move(x, y, z) {
        if (!(unlocked && deadman && validated && !estopped)) return null;
        return { x: clamp(x, CAP_XY), y: clamp(y, CAP_XY), z: clamp(z, CAP_Z) };
      },
    };
  }
  return { create, CAP_XY, CAP_Z, clamp };
})();
if (typeof module !== 'undefined') module.exports = XGGovernor;
