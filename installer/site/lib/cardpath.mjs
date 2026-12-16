// Where install files go on the card. One contract (docs/firstboot.md "The card"): a plan path is a path on the ETERNALOS
// volume (exFAT, mounted at /storage/eternalos), and first boot scans `<volume>/system/{3ds,ds,dsi}` and reads
// `<volume>/system/setup.json` (sysbridge/firstboot.py DEFAULT_ROOTS). The Connect `system` root is that `system/` folder.
export const SYSTEM_DIR = 'system/';

/** The plan path of a file given relative to the system folder: `3ds/sysdata/aes_keys.txt`, `ds/bios9.bin`, `setup.json`. */
export const installPlanFor = (rel) => SYSTEM_DIR + rel;

/** The bridge root and path a plan entry is PUT to; null when the entry is not under the system folder. */
export function rootAndPath(planPath) {
  return typeof planPath === 'string' && planPath.startsWith(SYSTEM_DIR) && planPath.length > SYSTEM_DIR.length
    ? { root: 'system', path: planPath.slice(SYSTEM_DIR.length) }
    : null;
}
