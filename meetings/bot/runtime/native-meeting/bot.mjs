/** Worker entry of an operator's private bot image: Zoom meetings through the operator-supplied
 * Meeting SDK, every other platform through the browser as in the stock entry. No stock image,
 * Compose, Helm or Lite install starts this file. */
import {main} from '../../dist/index.js';
import {createNativeBackend} from './backend.mjs';

// Read once, then out of the environment, so no browser this image starts can inherit it.
const env={...process.env};
delete process.env.ZOOM_CLIENT_SECRET;

main(process.env,{backend:inv=>inv.platform==='zoom'?createNativeBackend(inv,{env}):undefined})
 .then(code=>process.exit(code)).catch(error=>{console.error(error);process.exit(1);});
