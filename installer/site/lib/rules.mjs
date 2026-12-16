// What a user's 3DS files folder must contain. Names are layout, not content: nothing here names or hashes any
// Nintendo file. The check runs in the browser before a single byte is sent to the device.
//
// Layout (all paths relative to the folder the user picks):
//   sysdata/aes_keys.txt   key/config file, text lines "name=<hex>"
//   firmware/*.cia         the firmware package set, each file a CIA container
//   nand/, sdmc/           optional console data trees, copied as they are
export const RULES = {
  keyFile: { path: 'sysdata/aes_keys.txt', minBytes: 64, maxBytes: 256 * 1024, minKeys: 4 },
  firmware: { dir: 'firmware', ext: '.cia', minCount: 1, minBytes: 64 * 1024, maxBytes: 4 * 1024 * 1024 * 1024 },
  optionalDirs: ['nand', 'sdmc'],
  cia: { headerSize: 0x2020, minHeaderBytes: 0x20 }, // CIA header field 0: header size, always 0x2020
  maxFiles: 200000,
  destPrefix: 'system/3ds/', // a path on the ETERNALOS volume (docs/firstboot.md "The card"): first boot scans <volume>/system/3ds
};
