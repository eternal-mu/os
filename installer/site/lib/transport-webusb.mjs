// WebUSB transport for the loader's vendor interface. Takes any object with the WebUSB device API, so the page passes
// a device from navigator.usb and the tests pass one from the `usb` npm package's WebUSB implementation.

export const LOADER_IDS = { vendorId: 0x1209, productId: 0x0001 }; // installer loader (RAM image)
export const RUNNING_IDS = { vendorId: 0x1209, productId: 0x0002 }; // the running OS (usbbridge/gadget.py); both placeholders until a real PID is assigned
export const DEVICE_FILTERS = [LOADER_IDS, RUNNING_IDS]; // navigator.usb.requestDevice({ filters: DEVICE_FILTERS })
export const INTERFACE_FILTER = { classCode: 0xff, subclassCode: 0x44, protocolCode: 0x53 };

export class WebUsbTransport {
  constructor(device, { timeoutMs = 30000 } = {}) { this.dev = device; this.timeoutMs = timeoutMs; this.recvSize = 64 * 1024; }

  /** Open the device and claim the first interface that matches the loader's class triple. */
  async open() {
    const d = this.dev;
    if (!d.opened) await d.open();
    if (d.configuration === null || d.configuration === undefined) await d.selectConfiguration(1);
    let found = null;
    for (const i of d.configuration.interfaces) {
      for (const a of i.alternates) {
        if (a.interfaceClass === 0xff && a.interfaceSubclass === 0x44 && a.interfaceProtocol === 0x53) found = { i, a };
      }
    }
    if (!found) throw new Error('This device is not an EternalOS device');
    await d.claimInterface(found.i.interfaceNumber);
    const eps = found.a.endpoints;
    this.inEp = eps.find((e) => e.direction === 'in' && e.type === 'bulk').endpointNumber;
    this.outEp = eps.find((e) => e.direction === 'out' && e.type === 'bulk').endpointNumber;
    this.iface = found.i.interfaceNumber;
    return this;
  }

  async send(bytes) {
    const r = await this.dev.transferOut(this.outEp, bytes);
    if (r.status !== 'ok') throw new Error(`USB write failed: ${r.status}`);
  }

  async recv() {
    const t = new Promise((_, rej) => setTimeout(() => rej(new Error('The device stopped answering')), this.timeoutMs));
    const r = await Promise.race([this.dev.transferIn(this.inEp, this.recvSize), t]);
    if (r.status !== 'ok') throw new Error(`USB read failed: ${r.status}`);
    return new Uint8Array(r.data.buffer, r.data.byteOffset, r.data.byteLength);
  }

  async close() { try { await this.dev.releaseInterface(this.iface); } catch {} try { await this.dev.close(); } catch {} }
}
