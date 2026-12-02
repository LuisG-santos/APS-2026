// Só lê variáveis da sessão. Não abre .env, kubeconfig ou Secret existente.
import { mkdir, writeFile, access } from 'node:fs/promises'
const destino = new URL('../../k8s/', import.meta.url)
const servicos = [ ['alagamento','alagamento','ALAGAMENTO'], ['qualidade-ar','qualidade_ar','QUALIDADE_AR'], ['transito','transito','TRANSITO'], ['alertas','alertas','ALERTAS'] ]
function senha(chave) { const s=process.env[chave];if(!s || s.length<12) throw Error('Configure '+chave+' com ao menos 12 caracteres.');return s }
function url(user,pass,schema){const u=new URL('postgresql://banco:5432/aps');u.hostname=process.env.ISOLAMENTO_DB_HOST??'banco';u.pathname='/'+(process.env.POSTGRES_DB??'aps');u.username=user;u.password=pass;u.searchParams.set('schema',schema);u.searchParams.set('connection_limit','5');u.searchParams.set('pool_timeout','3');u.searchParams.set('connect_timeout','2');return u.toString()}
async function main(){
 const migracao=senha('MIGRATION_DB_PASSWORD')
 const arquivos=servicos.map(([nome,schema,chave])=>({nome:'02-'+nome+'-secret.local.yaml',secret:'aps-db-'+nome,data:{DATABASE_URL:url('aps_'+schema,senha(chave+'_DB_PASSWORD'),schema)}}))
 arquivos.push({nome:'02-migracao-secret.local.yaml',secret:'aps-db-migracao',data:Object.fromEntries(servicos.map(([,schema,chave])=>['MIGRATION_DATABASE_URL_'+chave,url('aps_migracao',migracao,schema)]))})
 await mkdir(destino,{recursive:true})
 for(const a of arquivos){try{await access(new URL(a.nome,destino));throw Error('Arquivo existente; credenciais preservadas. Revise a atualizacao explicitamente.')}catch(e){if(e.code!=='ENOENT')throw e}}
 for(const a of arquivos){const file=new URL(a.nome,destino);await writeFile(file,JSON.stringify({apiVersion:'v1',kind:'Secret',metadata:{name:a.secret,namespace:'aps'},type:'Opaque',stringData:a.data},null,2)+'\n',{mode:0o600,flag:'wx'});console.log('Criado '+a.nome+'; valores nao exibidos.')}
}
main().catch(error=>{console.error(error.message);process.exitCode=1})
