/** The operator's Meeting SDK app credentials, and the short-lived JWT signed with them.
 *
 * The client secret stays in the bot process: the native subprocess receives only the JWT. No error
 * here quotes a value or a path. */
import {createHmac} from 'node:crypto';
import {readFileSync} from 'node:fs';
const fault=code=>Object.assign(new Error(code),{code});

/** `ZOOM_CLIENT_SECRET_FILE` (a mounted secret) or `ZOOM_CLIENT_SECRET`, never both. */
export function readCredentials(env){
 const clientId=env.ZOOM_CLIENT_ID?.trim(),file=env.ZOOM_CLIENT_SECRET_FILE?.trim(),inline=env.ZOOM_CLIENT_SECRET?.trim();
 if(!clientId||(!file&&!inline))throw fault('credentials_missing');
 if(file&&inline)throw fault('credentials_ambiguous');
 let clientSecret=inline;
 if(file){try{clientSecret=readFileSync(file,'utf8').trim();}catch{throw fault('credentials_unreadable');}}
 if(!clientSecret)throw fault('credentials_missing');
 return {clientId,clientSecret};
}

/** Longer than the default 4 h active cap; the SDK accepts 30 min to 48 h. */
export const JWT_LIFETIME_SEC=6*60*60;
const encode=value=>Buffer.from(JSON.stringify(value)).toString('base64url');
export function signMeetingJwt({clientId,clientSecret},nowMs=Date.now()){
 const iat=Math.floor(nowMs/1000)-30,exp=iat+JWT_LIFETIME_SEC;   // 30 s back for a fast host clock
 const body=`${encode({alg:'HS256',typ:'JWT'})}.${encode({appKey:clientId,iat,exp,tokenExp:exp})}`;
 return `${body}.${createHmac('sha256',clientSecret).update(body).digest('base64url')}`;
}
