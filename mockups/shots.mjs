import {findChrome} from "./settings/test.mjs";
import {chromium} from "playwright-core";
import {readdirSync} from "node:fs";

const b=await chromium.launch({executablePath:findChrome()});
const p=await b.newPage({viewport:{width:900,height:1180}});
for (const dir of ["settings","overlay"]) {
  const shots = new URL(dir+"/shots/",import.meta.url);
  for (const file of readdirSync(shots)) {
    if (!file.endsWith(".png") || file==="before-after.png") continue;
    const go = file.slice(0,-4).replace("-light","&theme=light").replaceAll("-",",");
    await p.goto(new URL(dir+"/index.html?go="+go,import.meta.url).href);
    await p.waitForTimeout(230);
    await p.screenshot({path:new URL(file,shots).pathname});
  }
}
await b.close();
