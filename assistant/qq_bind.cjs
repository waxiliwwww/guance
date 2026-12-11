const fs=require('node:fs');const path=require('node:path');const cp=require('node:child_process');
(async()=>{
const {startQrConnect}=await import('@tencent-connect/qqbot-connector');
const dir=path.join(process.env.GUANCE_ASSISTANT_DATA_DIR||path.resolve(__dirname,'../data/assistant'),'qq-state');fs.mkdirSync(dir,{recursive:true});
const python=process.env.GUANCE_PYTHON||path.resolve(__dirname,'../.venv/Scripts/python.exe');
if(fs.existsSync(path.join(dir,'credentials.json')))process.exit(0);
startQrConnect({
 onSuccess(credentials){if(credentials.length!==1)throw Error('Expected one bot');fs.writeFileSync(path.join(dir,'credentials.json'),JSON.stringify(credentials[0]),{mode:0o600});console.log('QQ binding saved');process.exit(0)},
 onFailure(){console.error('QQ binding failed');process.exit(1)},
 onQrDisplayed(url){fs.writeFileSync(path.join(dir,'qr.json'),JSON.stringify({url,created:Date.now()}));cp.execFileSync(python,['-c',"import sys,qrcode;qrcode.make(sys.argv[1]).save(sys.argv[2])",url,path.join(dir,'qr.png')]);console.log('QR refreshed')},
 onQrExpired(){console.log('QR expired; refreshing')}
},{displayQrCodeToConsole:false});
})().catch(()=>{console.error('Binding initialization failed');process.exit(1)});
