const panel=document.querySelector('#panel'), steps=document.querySelector('#steps'),
 tools=document.querySelector('#tools'), errorBox=document.querySelector('#error')
const questions=[
 ['이름','안녕하세요! 자기평가를 시작할게요. 명부의 성함이 맞는지 확인해 주세요.',''],
 ['소속과 직무','맡고 계신 직무를 골라 주세요. 직접 입력해도 됩니다.','예) 서비스팀 · 고객 지원'],
 ['평가 기간','어느 기간의 업무를 돌아볼까요? 골라 주세요.','예) 2026년 하반기'],
 ['목표','이번 기간에 맡은 가장 중요한 목표는 무엇이었나요?','목표와 달성 기준을 적어주세요.'],
 ['성과','목표를 위해 직접 한 일과 그 결과를 알려주세요.','수치나 전후 차이, 확인할 수 있는 사례가 있으면 좋아요.'],
 ['협업','동료와 함께 문제를 해결한 사례가 있나요?','본인의 역할과 팀에 미친 영향을 적어주세요.'],
 ['개선점','아쉬웠던 점과 그 경험에서 배운 점은 무엇인가요?','다시 한다면 어떤 방법을 시도할까요?'],
 ['다음 목표','다음 기간의 목표와 필요한 지원을 알려주세요.','기한과 성공 기준을 함께 적어보세요.']
]
const criteria=['목표 달성','협업','문제 해결']
// 2~6번 질문의 선택 항목. 2·3번은 하나를 고르고, 4~6번은 여러 개를 고를 수 있다.
const year=new Date().getFullYear(), half=new Date().getMonth()<6
const choices={
 1:['고객 지원','영업','마케팅','기획','개발','디자인','품질 관리','생산·운영','인사·총무','재무·회계'],
 2:[...(half?[year+'년 상반기',year-1+'년 하반기']:[year+'년 하반기',year+'년 상반기']),year+'년 연간',year-1+'년 연간',
  ...[1,2,3,4].map(q=>year+'년 '+q+'분기')],
 3:['매출·고객 확대','고객 만족 향상','품질 개선','업무 효율화','비용 절감','신규 과제 완수','일정 준수','역량 강화'],
 4:['목표 초과 달성','목표 달성','목표 일부 달성','진행 중','처리 시간 단축','오류 감소','비용 절감','고객 만족 향상'],
 5:['팀 내 업무 분담','타 부서 협업','고객·외부 업체 협의','의견 조율','지식 공유','동료 업무 지원','공동 문제 해결','해당 사례 없음']
}
let answers=[],key='',me={},expired=null,idle=0,collect=null
document.querySelector('a[href="'+location.pathname+'"]').className='active'
const characters={'김하늘':'🐬','이도윤':'🦊','박서진':'🐼','최가온':'🐨','정유진':'🦁','한지호':'🦉','오수아':'🐰','강민재':'🐯','문채원':'🐣','배현우':'🐻','신다은':'🐧','장시윤':'🐿️','임나래':'🐱','류건우':'🐳','서지율':'🦦','평가자':'🦌'}
function character(p){
 const id=String(p.number||p.name||'')
 const fixed=id.startsWith('DEMO-')&&Object.hasOwn(characters,id.slice(5))?characters[id.slice(5)]:null
 const options=['🐶','🦝','🐸','🦄','🐝','🦜','🐢','🐙','🐹','🦋']
 return fixed||options[Array.from(id).reduce((v,c)=>(v*31+c.codePointAt(0))>>>0,0)%options.length]
}
function personLabel(p){return character(p)+' '+p.name}
function el(parent,tag,text='',cls=''){
 const n=document.createElement(tag)
 n.textContent=text
 n.className=cls
 parent.append(n)
 return n
}
function button(parent,text,action,primary=false){
 const b=el(parent,'button',text,primary?'primary':'')
 b.type='button'
 b.onclick=async()=>{
  errorBox.textContent=''
  b.disabled=true
  try{await action()}catch(e){errorBox.textContent=e.message}
  finally{b.disabled=false}
 }
 return b
}
function field(parent,label,tag='input'){
 const l=el(parent,'label',label)
 const input=el(l,tag)
 input.autocomplete='off'
 return input
}
async function api(path,data){
 const headers={'Content-Type':'application/json'}
 if(key)headers.Authorization='Bearer '+key
 const r=await fetch(path,{headers,method:data?'POST':'GET',body:JSON.stringify(data)})
 const result=await r.json()
 if(!r.ok){
  if(r.status===401&&key&&expired)expired()
  throw Error(result.message)
 }
 return result
}
function page(title){
 collect=null
 for(const n of [panel,steps,tools,errorBox])n.replaceChildren()
 el(panel,'h2',title)
 if(me.number)el(tools,'div',personLabel(me),'identity')
}
async function start(){
 const now=await api('/status')
 if(!now.can_submit)return closed(now)
 const saved=(await api('/draft')).answers
 answers=saved.length?saved:[me.name]
 answers[0]=me.name
 const next=questions.findIndex((q,i)=>!answers[i])
 if(!saved.length)ask(0)
 else if(next<0)preview()
 else ask(next)
}
function day(value){return new Date(value+'T00:00:00').toLocaleDateString('ko-KR',{dateStyle:'medium'})}
function closed(now){
 page(now.submitted?'이번 회차 제출을 마쳤습니다':'지금은 제출 기간이 아닙니다')
 el(panel,'p',now.cycle+' · '+now.state+(now.ends?' · 제출 마감 '+day(now.ends):''))
 if(now.next)el(panel,'p','다음 회차 · '+now.next.name+' · '+day(now.next.starts)+' 시작')
 button(panel,'내 평가 결과',mine,true)
 button(tools,'내 업무 기록',workLog)
 button(tools,'로그아웃',employee)
}
function saveDraft(){
 if(collect)collect()
 return api('/draft',{answers:Array.from(answers,a=>a||'')})
}
function ask(i,editing=false){
 page(editing?'답변 수정':'자기평가 대화')
 questions.forEach(([name],j)=>el(steps,'div',(j===i?(i+1)+'/8  ':answers[j]?'✓  ':j+1+'  ')+name,'step'+(i===j?' current':'')))
 if(i===0){button(tools,'내 업무 기록',workLog);button(tools,'내 평가 결과',mine);button(tools,'로그아웃',employee)}
 if(i&&!editing)el(panel,'div',answers[i-1],'answer')
 el(panel,'div',questions[i][1],'bubble')
 const input=field(panel,questions[i][0],i<3?'input':'textarea')
 input.rows=5
 const compose=picker(panel,input,i)
 input.readOnly=i===0
 collect=()=>{answers[i]=compose()}
 input.maxLength=[60,100,60][i]||(choices[i]?1350:1500)
 input.placeholder=questions[i][2]
 el(panel,'p','업무와 관련된 내용만 작성하세요. 단계를 넘길 때마다 임시 저장되며, 제출 전에는 본인만 볼 수 있습니다.')
 const row=el(panel,'div','','row')
 if(i&&!editing)button(row,'이전',()=>{answers[i]=compose();ask(i-1)})
 const next=button(row,editing?'수정 완료':i===7?'전체 검토':'다음 →',()=>{
  const value=compose()
  if(!value)throw Error(choices[i]?'항목을 고르거나 답변을 입력해 주세요.':'답변을 입력해 주세요.')
  answers[i]=value
  saveDraft().catch(failed)
  if(editing||i===7)preview()
  else ask(i+1)
 },true)
 input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing&&(i<3||e.ctrlKey||e.metaKey)){e.preventDefault();next.click()}}
 if(i>=3)workBox(panel,i,input)
 if(i===6){
  const d=el(panel,'details','','guide')
  el(d,'summary','회사가 고쳐야 할 문제인가요?')
  el(d,'p','여기 적은 답변은 평가자만 봅니다. 회사 차원의 문제라면 따로 접수해야 담당자가 처리합니다.')
  button(d,'내부 문제로도 접수하기',()=>issueBox(d,{kind:'업무 개선',body:input.value}))
 }
 guide(panel,i,input)
 if(i||editing)input.focus()
}
function picker(parent,input,i){
 const saved=answers[i]||(i===1?me.team:'')
 if(!choices[i]){input.value=saved;return()=>input.value.trim()}
 const multi=i>2, box=el(parent,'div','','choices'), chips=[]
 box.setAttribute('role','group')
 box.setAttribute('aria-label',questions[i][0]+' 선택 항목')
 const found=multi&&saved.match(/^선택: ([^\n]*)\n?([^]*)$/)
 const picks=new Set(found?found[1].split(', '):[])
 input.value=found?found[2]:saved
 const full=c=>i===1?me.team+' · '+c:c
 const paint=()=>chips.forEach((b,j)=>{
  const on=multi?picks.has(choices[i][j]):input.value===full(choices[i][j])
  b.setAttribute('aria-pressed',on)
 })
 for(const c of choices[i])chips.push(button(box,c,()=>{
  if(!multi)input.value=full(c)
  else picks.has(c)?picks.delete(c):picks.add(c)
  paint()
 }))
 input.addEventListener('input',paint)
 paint()
 input.parentElement.before(box)
 if(multi)el(parent,'p','여러 개를 고를 수 있습니다. 구체적인 사례나 수치를 덧붙이면 평가에 도움이 됩니다.')
 return()=>[picks.size?'선택: '+choices[i].filter(c=>picks.has(c)).join(', '):'',input.value.trim()].filter(Boolean).join('\n')
}
function report(parent,values,decision,edit=false,sources=[]){
 values.forEach((value,i)=>{
  const r=el(parent,'div','','row')
  el(r,'b',questions[i][0])
  if(edit)button(r,'수정',()=>ask(i,true))
  el(parent,'p',value)
  if(i>=3)for(const c of sources[i-3]||[])reference(parent,c)
 })
 if(decision){
  el(parent,'h2','평가 결과')
  criteria.forEach((c,i)=>el(parent,'p',c+'   '+decision.scores[i]+' / 5'))
  el(parent,'div',decision.note,'bubble')
 }
}
function preview(){
 page('제출 전 확인')
 report(panel,answers,null,true)
 el(panel,'p','제출하면 담당 평가자가 전체 답변을 볼 수 있으며 평가가 확정되기 전에는 제출 마감일까지 회수해 고칠 수 있습니다. 답변은 평가와 MVP 후보 검색에 쓰입니다. 회사가 등록한 업무 성과, 출퇴근, AI 사용 자료도 평가 참고 자료로 쓰일 수 있으며, 확정된 결과와 계산 근거는 내 평가 결과에서 볼 수 있습니다. 점수와 MVP는 시스템이 아니라 평가자가 결정합니다.')
 const policy=el(panel,'div')
 const submit=button(panel,'평가 제출',async()=>{
  await api('/submit',{answers,revision:Number(submit.dataset.revision)})
  answers=[]
  page('제출이 완료되었습니다')
  el(panel,'p','평가가 확정되면 개인 코드로 로그인해 결과를 확인할 수 있습니다.')
  button(panel,'내 평가 결과',mine,true)
  window.scrollTo(0,0)
 },true)
 reviewPolicy(policy,submit)
 window.scrollTo(0,0)
}
async function mine(){
 const [rows,ai]=await Promise.all([api('/mine'),api('/ai/mine')])
 page('내 평가 결과')
 if(ai.length)aiResults(panel,ai)
 button(tools,'자기평가 시작',start)
 button(tools,'내 업무 기록',workLog)
 button(tools,'로그아웃',employee)
 if(!rows.length)el(panel,'p','아직 제출한 자기평가가 없습니다.')
 rows.forEach((r,i)=>{
  const d=el(panel,'details')
  d.open=i===0
  el(d,'summary',(r.decision?'[평가 완료] ':'[검토 대기] ')+r.answers[2]+' #'+r.id)
  const body=el(d,'div')
  el(body,'p','제출 '+time(r.created))
  el(body,'p',r.cycle)
  report(body,r.answers,r.decision)
  if(r.can_withdraw)button(body,'회수해서 고치기',async()=>{
   if(!confirm('제출을 회수할까요? 마감 전에 다시 제출하지 않으면 미제출로 처리됩니다.'))return
   await api('/withdraw',{id:r.id})
   await start()
  })
  history(body,r.versions)
  for(const a of r.appeals){
   const box=el(body,'div','','notice')
   el(box,'b','이의 제기 · '+a.state+' · '+time(a.created))
   el(box,'p',a.reason)
   if(a.answer)el(box,'p','답변 · '+a.answer)
   if(a.state==='접수')button(box,'이의 제기 취소',async()=>{
    if(!confirm('이의 제기를 취소할까요?'))return
    await api('/appeal/cancel',{id:a.id})
    await mine()
   })
  }
  if(r.appeal_until){
   const box=el(body,'details','','guide')
   el(box,'summary','이의 제기 · '+day(r.appeal_until)+'까지')
   el(box,'p','평가에 참여하지 않은 검토자가 확인합니다. 원래 평가자에게는 진행 상태만 보이고 작성한 내용은 보이지 않습니다. 같은 결과에는 한 번만 제기할 수 있습니다.')
   const reason=field(box,'다시 확인이 필요한 항목과 근거','textarea')
   reason.rows=4
   reason.maxLength=1500
   button(box,'이의 제기',async()=>{
    if(reason.value.trim().length<10)throw Error('내용을 10자 이상 적어 주세요.')
    if(!confirm('이의를 제기할까요?'))return
    await api('/appeal',{review:r.id,reason:reason.value})
    await mine()
   },true)
  }
 })
}
// 3번 답변('2026년 하반기' 등)에서 업무를 찾을 기간을 정한다. 알 수 없으면 전체 기간.
function periodOf(value=''){
 const m=value.match(/(\d{4})년\s*(상반기|하반기|연간|([1-4])분기)/)
 if(!m)return{}
 const [from,to]=m[2]==='상반기'?[1,6]:m[2]==='하반기'?[7,12]:m[3]?[m[3]*3-2,m[3]*3]:[1,12]
 const two=n=>String(n).padStart(2,'0')
 return{start:m[1]+'-'+two(from)+'-01',end:m[1]+'-'+two(to)+'-'+new Date(m[1],to,0).getDate()}
}
// 고른 기록을 날짜순으로 정리해 기존 답변 뒤에 붙인다. 이미 있는 줄은 건너뛴다.
function mergeWork(text,items,limit){
 const lines=[...items].sort((a,b)=>a.day.localeCompare(b.day)).map(x=>{
  const body=(x.body||'').replace(/\s*\n\s*/g,' ')
  const same=body.startsWith(x.title.replace(/…$/,''))
  return'- '+Number(x.day.slice(5,7))+'월 '+Number(x.day.slice(8))+'일 · '+(same?body:x.title+(body?': '+body:''))
 }).filter(x=>!(text||'').includes(x))
 const value=[(text||'').trim(),...lines].filter(Boolean).join('\n')
 if(value.length>limit)throw Error('답변이 '+limit.toLocaleString()+'자를 넘습니다. 항목을 줄여 주세요.')
 return value
}
function check(parent,text,value){
 const l=el(parent,'label','','check'), input=el(l,'input')
 input.type='checkbox'
 input.checked=value
 l.append(text)
 return input
}
function fold(title){
 const d=el(panel,'details')
 el(d,'summary',title)
 return el(d,'div')
}
// 엑셀에서 저장한 한글 CSV(EUC-KR)도 읽는다.
async function readFile(file,target,limit){
 const f=file.files[0]
 if(!f)return
 errorBox.textContent=''
 if(f.size>limit){errorBox.textContent=Math.floor(limit/1000)+'KB 이하의 파일로 나눠 주세요.';return}
 const data=await f.arrayBuffer()
 try{target.value=new TextDecoder('utf-8',{fatal:true}).decode(data)}
 catch(e){target.value=new TextDecoder('euc-kr').decode(data)}
}
const AI_NOTE='회사 평가 기준(목표 달성·협업·문제 해결)의 점수가 아니며 합산하지 않습니다. 평가자가 참고하는 자료입니다.'
function aiResults(parent,rows){
 const d=el(parent,'details')
 el(d,'summary','AI 평가 참고 자료 '+rows.length+'건')
 el(d,'p',AI_NOTE)
 for(const r of rows){
  const box=el(d,'div','','notice')
  el(box,'b',day(r.start)+' ~ '+day(r.end)+' · 참고 점수 '+r.total+' / 5 · '+time(r.created))
  el(box,'p',r.opinion)
  for(const i of r.items)el(box,'p',i.name+' · '+(i.score===null?'자료 부족':r.scores[i.key]+'점'+(r.scores[i.key]===i.score?'':' (계산 '+i.score+'점에서 평가자가 조정)'))+'\n'+[i.detail,...i.evidence].join('\n'))
  r.notes.forEach(n=>el(box,'p',n))
 }
}
// 내부 문제 접수 양식. 내부 문제 탭, 업무RAG, 자기평가 7번에서 함께 쓴다.
function issueForm(parent,d,draft,done){
 const box=el(parent,'div','','guide')
 const kind=field(box,'종류','select')
 kind.add(new Option('업무 개선 · 절차, 시스템, 규정','업무 개선'))
 kind.add(new Option('고충 · 괴롭힘, 성희롱, 부당한 대우','고충'))
 kind.value=draft.kind
 const note=el(box,'p')
 const body=field(box,'어떤 문제인가요?','textarea')
 body.rows=4
 body.maxLength=1500
 body.value=draft.body||''
 body.placeholder='언제, 어떤 일이 있었고 어떤 영향이 있었는지 적어 주세요.'
 const hidden=check(box,'익명으로 접수(처리 결과를 개인별로 안내받을 수 없습니다)',false)
 const send=button(box,'접수하기',async()=>{
  if(body.value.trim().length<10)throw Error('문제 내용을 10자 이상 적어 주세요.')
  if(!confirm(kind.value==='고충'?'고충 담당자에게 접수할까요?':'내부 문제로 접수할까요? 관리자가 내용을 봅니다.'))return
  const r=await api('/issues/add',{kind:kind.value,body:body.value,anonymous:hidden.checked})
  box.replaceChildren()
  el(box,'b','접수했습니다.'+(r.section?' 관련 규정 · '+r.section:''))
  if(done)await done()
 },true)
 const show=()=>{
  const care=kind.value==='고충'
  note.textContent=(care?d.blocked||'고충 담당자('+d.officer+')만 내용을 봅니다. 평가자와 관리자에게는 보이지 않습니다.':'관리자가 확인해 담당자와 기한을 정합니다. 담당자에게는 작성자를 알리지 않습니다. 평가에는 쓰이지 않습니다.')
   +(care&&d.exposed?'\n⚠ 지금은 개인 코드 없이 들어가는 시연 설정이라 다른 사람이 볼 수 있습니다. 실제 고충은 적지 마세요.':'')
  send.disabled=care&&!d.officer
 }
 kind.onchange=show
 show()
}
async function issueBox(parent,draft){
 if(parent.querySelector('.guide'))return
 issueForm(parent,await api('/issues/data'),draft)
}
function workBox(parent,i,input){
 const box=el(parent,'details','','guide'), period=periodOf(answers[2])
 el(box,'summary','업무RAG · 질문하고 불러오기')
 const query=field(box,'내가 한 일 중 무엇을 찾을까요?')
 query.placeholder=['예) 매출 목표와 관련된 일','예) 처리 시간을 줄인 일','예) 다른 팀과 함께한 일','예) 오류나 지연이 있었던 일','예) 아직 끝나지 않은 일'][i-3]
 query.maxLength=300
 const only=period.start?el(el(box,'label','','check'),'input'):null
 if(only){only.type='checkbox';only.checked=true;only.after(answers[2]+' 기록만 찾기')}
 const row=el(box,'div','','row'), output=el(box,'div')
 const find=async q=>{
  const r=await api('/work/search',{query:q,...(only&&only.checked?period:{})})
  output.replaceChildren()
  if(!r.items.length){
   el(output,'p',r.searched?'관련 기록을 찾지 못했습니다. 다른 단어로 질문해 주세요.':'이 기간의 업무 기록이 없습니다. 왼쪽의 내 업무 기록에서 먼저 등록해 주세요.')
   return
  }
  el(output,'p',(r.recent?'최근 업무 기록입니다. ':'관련 있는 순서입니다. ')+'답변에 넣을 항목을 고르세요.')
  const picks=r.items.map(item=>{
   const l=el(output,'label','','check pick'), c=el(l,'input')
   c.type='checkbox'
   const t=el(l,'span')
   el(t,'b',item.title)
   el(t,'small',item.day+' · '+item.source)
   if(item.body)el(t,'span',item.body)
   return[c,item]
  })
  button(output,'날짜순으로 정리해서 넣기',()=>{
   const chosen=picks.filter(([c])=>c.checked).map(([,item])=>item)
   if(!chosen.length)throw Error('넣을 항목을 하나 이상 골라 주세요.')
   input.value=mergeWork(input.value,chosen,input.maxLength)
   input.focus()
   saveDraft().catch(failed)
  },true)
 }
 const go=button(row,'질문하기',()=>find(query.value),true)
 button(row,'이 질문에 맞는 기록 찾기',()=>find([answers[3]||'','성과 결과 '+(answers[3]||''),'협업 협의 함께 공유 지원','오류 지연 문제 개선 누락','계획 예정 다음 목표'][i-3].replace(/^선택: |선택: /g,'').slice(0,300)))
 query.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)go.click()}
}
async function workLog(){
 if(collect)await saveDraft()
 const rows=await api('/work')
 page('내 업무 기록 '+rows.length+'건')
 button(tools,'자기평가로 돌아가기',()=>{location.href='/'})
 button(tools,'업무RAG',()=>{location.href='/agent'})
 button(tools,'내 평가 결과',mine)
 button(tools,'로그아웃',employee)
 el(panel,'p','평소 한 일을 적어 두면 자기평가를 쓸 때 질문해서 불러올 수 있습니다. 본인만 볼 수 있고, 답변에 넣어 제출한 내용만 평가자에게 전달됩니다.')
 const now=new Date(), box=el(panel,'div','','fields')
 const when=field(box,'날짜')
 when.type='date'
 when.value=new Date(now-now.getTimezoneOffset()*60000).toISOString().slice(0,10)
 const title=field(box,'업무 제목'), body=field(panel,'한 일과 결과(선택)','textarea')
 title.maxLength=100
 body.maxLength=1000
 body.rows=3
 button(panel,'기록 추가',async()=>{
  if(!title.value.trim())throw Error('업무 제목을 입력해 주세요.')
  await api('/work/add',{day:when.value,title:title.value,body:body.value})
  await workLog()
 },true)
 const many=el(panel,'details','','guide')
 el(many,'summary','여러 건 한꺼번에 불러오기')
 el(many,'p','한 줄에 한 건씩 날짜, 제목, 내용 순으로 적습니다.\n2026-10-05 응답 양식 개선: 문의 유형별 양식 6종을 만듦')
 const file=field(many,'텍스트 파일(.txt, .csv)에서 가져오기')
 file.type='file'
 file.accept='.txt,.csv,.md,text/plain,text/csv'
 const source=field(many,'붙여넣기','textarea')
 source.rows=6
 file.onchange=()=>readFile(file,source,50000)
 button(many,'모두 저장',async()=>{
  const r=await api('/work/import',{text:source.value})
  await workLog()
  errorBox.textContent=r.added+'건을 저장했습니다.'+(r.skipped?' 이미 있는 '+r.skipped+'건은 건너뛰었습니다.':'')
 },true)
 for(const r of rows){
  const card=el(panel,'div','','person')
  el(card,'b',r.day+' · '+r.title+(r.origin==='대화'?' · 대화에서 기록':''))
  if(r.body)el(card,'p',r.body)
  button(card,'삭제',async()=>{
   if(!confirm('이 업무 기록을 삭제할까요?'))return
   await api('/work/delete',{id:r.id})
   await workLog()
  })
 }
}
function history(parent,versions){
 if(versions.length<2)return
 const d=el(parent,'details')
 el(d,'summary','결과 변경 이력 '+versions.length+'건')
 for(const v of versions){
  const box=el(d,'div','','notice')
  el(box,'b','v'+v.version+' · '+v.kind+' · '+time(v.created)+(v.reviewer?' · '+v.reviewer:''))
  el(box,'p',criteria.map((c,i)=>c+' '+v.scores[i]).join(' · ')+'\n'+v.note+(v.reason?'\n사유 · '+v.reason:''))
 }
}
// 14분 동안 입력이 없으면 작성 중인 답변을 임시 저장하고 화면을 잠근다. 서버는 15분에 로그인을 끝낸다.
function touch(){
 clearTimeout(idle)
 if(key)idle=setTimeout(async()=>{
  if(collect)await saveDraft().catch(()=>{})
  leave()
  location.reload()
 },14*60*1000)
}
// 긴 답변을 쓰는 동안 서버 로그인이 끊기지 않게 5분마다 활동을 알린다.
let pinged=0
for(const name of ['keydown','pointerdown'])addEventListener(name,()=>{
 touch()
 if(key&&Date.now()-pinged>5*60*1000){pinged=Date.now();api('/me').catch(()=>{})}
})
function leave(){if(key)api('/logout',{done:true}).catch(()=>{});key='';sessionStorage.removeItem('login')}
for(const a of document.querySelectorAll('nav a'))a.onclick=async e=>{
 if(!collect||!key)return
 e.preventDefault()
 await saveDraft().catch(()=>{})
 location.href=a.href
}
async function signIn(title,next,resume=false){
 if(!resume)leave()
 me={}
 answers=[]
 page(title)
 expired=null
 const enter=async()=>{me=await api('/me');await next()}
 const mode=await api('/v1/auth')
 if(mode.auth==='entra')return enter()
 const judge=['/operator','/ai','/dashboard'].includes(location.pathname)
 const boss=location.pathname==='/admin'
 // 화면마다 들어갈 수 있는 사람만 고르게 한다. 관리자는 평가자 화면의 관리자용 통계도 본다.
 const people=mode.open?(await api('/v1/people')).filter(p=>boss?p.admin:!judge||p.evaluator||p.admin):null
 // 메뉴를 옮겨도 다시 로그인하지 않도록 이 브라우저 탭에만 로그인을 보관한다. 탭을 닫으면 사라진다.
 const saved=resume&&sessionStorage.getItem('login')
 const ready=()=>{
  expired=()=>{key='';expired=null;sessionStorage.removeItem('login');button(tools,'다시 로그인',()=>signIn(title,next))}
  touch()
 }
 if(saved){
  key=saved
  try{me=await api('/me')}catch(e){key='';sessionStorage.removeItem('login')}
  // 직원 이름으로 들어온 채 평가자 탭에 오면 빈 화면 대신 평가자를 고르게 한다. 직원 탭의 로그인은 그대로 둔다.
  if(key&&people&&(judge||boss)&&!people.some(p=>p.number===me.number)){
   key=''
   el(panel,'p',me.name+(boss?'님은 관리자가 아닙니다. 관리자 이름을 골라 주세요.':'님은 담당 직원이 없어 볼 평가가 없습니다. 평가자 이름을 골라 주세요.'))
  }
  if(key){
   ready()
   try{return await next()}catch(e){button(tools,'다른 계정으로 로그인',()=>signIn(title,next));throw e}
  }
 }
 const login=async(path,data)=>{
  const {token}=await api(path,data)
  key=token
  sessionStorage.setItem('login',token)
  try{await enter()}catch(e){leave();throw e}
  // 로그인이 끝나도 화면은 그대로 두어 작성 중인 내용을 복사할 수 있게 한다.
  ready()
 }
 let place=panel
 if(people){
  if(people.length){
   const who=field(panel,boss?'관리자 이름':judge?'평가자 이름':'내 이름','select')
   for(const p of people)who.add(new Option(personLabel(p)+' ('+p.number+') · '+p.team+(p.admin?' · 관리자':''),p.id))
   button(panel,location.pathname==='/agent'?'대화하기':'들어가기',()=>login('/enter',{id:Number(who.value)}),true)
  }else el(panel,'p',judge?'담당 직원이 배정된 평가자가 없습니다.':'등록된 직원이 없습니다.')
  place=fold('개인 코드로 로그인')
 }
 const code=field(place,'개인 코드')
 code.type='password'
 el(place,'p','코드를 모르거나 잃어버렸다면 관리자에게 재발급을 요청하세요.')
 const go=button(place,'로그인',async()=>{
  if(!code.value.trim())throw Error('개인 코드를 입력해 주세요.')
  await login('/login',{code:code.value.trim()})
 },true)
 code.onkeydown=e=>{if(e.key==='Enter')go.click()}
 if(place===panel)code.focus()
}
function employee(resume){return signIn('본인 확인',start,resume===true)}
function evaluator(resume){return signIn('평가자 로그인',list,resume===true)}
let chosenCycle=null
async function list(){
 const [all,cycles,appeals]=await Promise.all([api('/reviews'),api('/cycles'),api('/appeals')])
 if(chosenCycle===null)chosenCycle=cycles.find(c=>c.current).id
 const cycle=cycles.find(c=>c.id===chosenCycle), rows=all.filter(r=>r.cycle===chosenCycle)
 page('')
 if(cycles.length>1){
  const pick=field(panel,'평가 회차','select')
  for(const c of cycles)pick.add(new Option(c.name+' · '+c.state+' · 내 담당 '+all.filter(r=>r.cycle===c.id).length+'건',c.id))
  pick.value=chosenCycle
  pick.onchange=()=>{chosenCycle=Number(pick.value);list().catch(failed)}
 }
 if(cycle.ends)el(panel,'p',cycle.name+' · 제출 마감 '+day(cycle.ends)+' · 평가 마감 '+day(cycle.decide_ends))
 button(tools,'새로고침',list)
 button(tools,'로그아웃',evaluator)
 const groups=new Map()
 for(const r of rows)groups.set(r.employee,[...(groups.get(r.employee)||[]),r])
 const total=()=>panel.firstChild.textContent='검토 대기 '+rows.filter(r=>!r.done).length+'건 · 전체 '+rows.length+'건 · 직원 '+groups.size+'명'
 total()
 if(!rows.length)el(panel,'p','이 회차에 담당 직원이 제출한 자기평가가 없습니다. 담당 배정은 관리자가 합니다.')
 statistics()
 appealList(appeals)
 guide(panel,-1,null)
 if(rows.length)await finder(el(panel,'div','','guide'))
 for(const items of groups.values()){
  const group=el(panel,'div','','group'), head=el(group,'h3'), r=items[0]
  const count=()=>{
   head.textContent=personLabel(r)+' ('+r.number+') · '+r.team+' · 제출 '+items.length+'건 · 대기 '+items.filter(x=>!x.done).length+'건'
   total()
  }
  count()
  for(const x of items)entry(group,x,count)
 }
}
function time(value){
 return new Date(value.replace(' ','T')+'Z').toLocaleString('ko-KR',{dateStyle:'medium',timeStyle:'short'})
}
// 펼칠 때마다 새로 계산해 방금 확정한 결과도 반영한다.
function statistics(){
 const d=el(panel,'details','','guide')
 el(d,'summary','직원·평가자 통계')
 const box=el(d,'div')
 d.ontoggle=async()=>{
  if(!d.open)return
  try{showStats(box,await api('/stats',{cycle:chosenCycle}))}catch(e){failed(e)}
 }
}
const score=v=>v===null?'-':v.toFixed(1)
function tiles(parent,items){
 const row=el(parent,'div','','tiles')
 for(const [label,value] of items){const t=el(row,'div');el(t,'span',label);el(t,'b',value)}
}
// 값은 막대 옆에 글자로도 적는다.
function bars(parent,title,items,max,format){
 const f=el(parent,'div','','bars')
 el(f,'b',title)
 for(const [label,value] of items){
  const r=el(f,'div','','bar')
  r.title=label+' '+format(value)
  el(r,'span',label)
  el(el(r,'span','','track'),'i').style.width=(max&&value?value/max*100:0)+'%'
  el(r,'span',format(value))
 }
}
function grid(parent,heads,rows){
 const t=el(el(parent,'div','','scroll'),'table'), h=el(el(t,'thead'),'tr'), b=el(t,'tbody')
 for(const x of heads)el(h,'th',x).scope='col'
 for(const r of rows){const tr=el(b,'tr');for(const x of r)el(tr,'td',String(x))}
}
function showStats(box,s){
 box.replaceChildren()
 const e=s.employees, m=s.me
 el(box,'h3','직원 통계')
 if(!e.assigned&&!e.reviews)el(box,'p','이 회차에 담당 직원이 없습니다.')
 else{
  tiles(box,[['담당 직원',e.assigned+'명'],['제출한 직원',e.submitted+'명'],['확정한 평가',e.confirmed+' / '+e.reviews+'건'],['평균 점수',score(e.average)+' / 5']])
  if(e.confirmed){
   const pair=el(box,'div','','fields')
   bars(pair,'항목별 평균(5점 만점)',criteria.map((c,i)=>[c,e.criteria[i]]),5,score)
   bars(pair,'점수 분포(세 항목 합계)',e.spread.map((n,i)=>[i+1+'점',n]),Math.max(...e.spread),n=>n+'개')
  }
  grid(box,['직원','상태','최근 확정',...criteria,'평균','변화'],e.people.map(p=>[personLabel(p),
   !p.submitted?'미제출':p.waiting?'대기 '+p.waiting+'건':'확정',p.period||'-',...(p.scores||['-','-','-']),score(p.average),
   p.change===null?'-':p.change===0?'변화 없음':(p.change>0?'▲ ':'▼ ')+Math.abs(p.change).toFixed(1)]))
  el(box,'p','변화는 내가 담당한 바로 전 평가의 평균과 비교한 값입니다.')
 }
 el(box,'h3','내 평가 통계')
 tiles(box,[['확정한 평가',m.confirmed+'건'],['확정까지 평균',m.days===null?'-':m.days.toFixed(1)+'일'],['정정',m.corrected+'건'],['이의 제기 · 인용',m.appeals+' · '+m.upheld+'건']])
 if(m.confirmed&&s.overall)grid(box,['내가 준 점수','나','다른 평가자 평균','차이'],[...criteria.map((c,i)=>[c,m.criteria[i],s.overall.criteria[i]]),['전체',m.average,s.overall.average]].map(([c,a,b])=>[c,score(a),score(b),(a-b>0?'+':'')+(a-b).toFixed(1)]))
 else el(box,'p','다른 평가자와의 점수 비교는 나 말고 3명 이상이 평가를 확정하면 표시됩니다. 그보다 적으면 누가 준 점수인지 드러날 수 있습니다.')
 if(s.evaluators){
  el(box,'h3','평가자별 통계 · 관리자용')
  grid(box,['평가자','담당','확정','평균 점수','확정까지','정정','이의 · 인용'],s.evaluators.map(v=>[personLabel(v)+' · '+v.team,v.assigned+'명',v.confirmed+' / '+v.submitted+'건',score(v.average),v.days===null?'-':v.days.toFixed(1)+'일',v.corrected+'건',v.appeals+' · '+v.upheld+'건']))
  el(box,'p','확정한 직원이 3명보다 적은 평가자의 평균 점수는 표시하지 않습니다.')
 }
 el(box,'p','점수 차이는 담당 직원의 실제 성과 차이일 수도 있으므로, 평가자를 판단하는 근거로만 쓰지 마세요.')
}
async function finder(box){
 el(box,'h3','직원 MVP 찾기')
 const now=el(box,'p')
 const chosen=m=>now.textContent=m.id?'내가 선정한 MVP · '+personLabel(m)+' ('+m.number+') · '+m.reason:'아직 선정한 MVP가 없습니다.'
 chosen((await api('/mvp')).find(m=>m.cycle===chosenCycle)||{})
 const query=field(box,'어떤 강점을 가진 직원을 찾으시나요?')
 query.placeholder='예) 고객 불만을 줄인 직원'
 query.maxLength=200
 const presets=el(box,'div','','choices'), output=el(box,'div')
 for(const c of ['목표 달성','협업','문제 해결','고객 만족','품질 개선','업무 효율'])button(presets,c,()=>{query.value=c;return search()})
 const go=button(box,'후보 찾기',()=>search(),true)
 query.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)go.click()}
 box.append(output)
 async function search(){
  const r=await api('/mvp/search',{query:query.value,cycle:chosenCycle})
  output.replaceChildren()
  el(output,'p','담당 직원 '+r.searched+'명의 제출에서 찾았습니다. '+(r.by_rubric?'평가 기준 「'+r.document+'」 v'+r.revision+'의 항목으로 검색했습니다. ':'')
   +'질문과의 관련도 순이며 성과 순위가 아닙니다. 짧게 쓴 직원은 빠질 수 있으니 목록도 함께 확인하세요.')
  if(!r.candidates.length)el(output,'b','관련 근거를 찾지 못했습니다. 다른 단어로 검색해 주세요.')
  for(const c of r.candidates){
   const card=el(output,'div','','person')
   el(card,'b',personLabel(c)+' ('+c.number+') · '+c.team)
   el(card,'p',c.scores?criteria.map((n,i)=>n+' '+c.scores[i]).join(' · '):'평가 확정 전')
   for(const e of c.evidence)el(card,'div',(e.goal?'목표 · '+e.goal+'\n':'')+e.field+' · “'+e.quote+'”','answer')
   if(!c.scores){el(card,'p','아래 목록에서 평가를 확정하면 MVP로 선정할 수 있습니다.');continue}
   const reason=field(card,'선정 사유','textarea')
   reason.rows=2
   reason.maxLength=1000
   button(card,'MVP로 선정',async()=>{
    if(reason.value.trim().length<10)throw Error('선정 사유를 10자 이상 적어 주세요.')
    if(!confirm(c.name+'님을 MVP로 선정할까요? 이전에 선정한 직원이 있으면 바뀝니다.'))return
    chosen(await api('/mvp/select',{id:c.id,reason:reason.value}))
    now.scrollIntoView({block:'center'})
   },true)
  }
 }
}
function entry(parent,item,changed){
 const d=el(parent,'details'), summary=el(d,'summary'), body=el(d,'div')
 const label=()=>summary.textContent=(item.done?'[완료] ':'[대기] ')+item.period+' #'+item.id+(item.appeal?' · 이의 '+item.appeal:'')
 label()
 // 답변은 펼칠 때만 불러오며, 이때 열람 기록이 남는다.
 let loaded=false
 d.ontoggle=async()=>{
  if(!d.open||loaded)return
  loaded=true
  errorBox.textContent=''
  try{detail(body,await api('/review',{id:item.id}),()=>{item.done=true;label();changed()})}
  catch(e){loaded=false;d.open=false;errorBox.textContent=e.message}
 }
}
function detail(body,r,confirmed){
 const show=()=>{
  body.replaceChildren()
  el(body,'p','제출 '+time(r.created))
  el(body,'p',r.revision?'제출 기준 · '+r.document+' · v'+r.revision+' · 각 답변 아래에서 관련 조항을 확인하세요.':'기준 등록 이전 제출 건')
  report(body,r.answers,r.decision,false,r.evidence)
  if(!r.decision)return
  const last=r.versions[0]
  el(body,'p',last.kind+' · '+(last.reviewer||'기록 없음')+' · '+time(last.created))
  if(r.appeal)el(body,'p','이의 제기 · '+r.appeal.state+(r.locked?' · 검토가 끝날 때까지 정정할 수 없습니다.':''))
  history(body,r.versions)
  if(r.locked)return
  const box=el(body,'details')
  el(box,'summary','결과 정정')
  el(box,'p','이전 결과와 정정 사유가 이력에 남고 직원에게 공개됩니다.')
  const read=scoring(box,r.decision), reason=field(box,'정정 사유','textarea')
  reason.rows=2
  reason.maxLength=1000
  button(box,'정정 확정',async()=>{
   const decision=read()
   if(reason.value.trim().length<10)throw Error('정정 사유를 10자 이상 적어 주세요.')
   if(!confirm('결과를 정정하고 직원에게 공개할까요?'))return
   Object.assign(r,{decision},await api('/correct',{id:r.id,version:last.version,reason:reason.value,...decision}))
   show()
  },true)
 }
 show()
 if(r.decision)return
 el(body,'h2','평가 작성')
 el(body,'p','업무 사례와 직무 기대 수준을 기준으로 평가하세요.')
 const read=scoring(body)
 if(r.ai){
  aiResults(body,[r.ai])
  button(body,'AI 평가 의견을 피드백에 넣기',()=>{
   const note=body.querySelector('label > textarea')
   note.value=[note.value.trim(),r.ai.opinion].filter(Boolean).join('\n').slice(0,1500)
  })
 }
 button(body,'평가 확정',async()=>{
  const decision=read()
  if(!confirm('점수와 피드백이 직원에게 공개됩니다. 이후에는 사유를 남겨야만 정정할 수 있습니다. 확정할까요?'))return
  Object.assign(r,{decision},await api('/decision',{id:r.id,...decision}))
  show()
  confirmed()
 },true)
}
function scoring(parent,old){
 const selects=criteria.map((c,k)=>{
  const s=field(parent,c,'select')
  ;['점수 선택','1 · 개선 필요','2 · 일부 충족','3 · 기대 충족','4 · 기대 초과','5 · 탁월'].forEach((t,i)=>s.add(new Option(t,i)))
  if(old)s.value=old.scores[k]
  return s
 })
 const note=field(parent,'평가 근거와 다음 성장 제안','textarea')
 note.rows=4
 note.maxLength=1500
 if(old)note.value=old.note
 return()=>{
  const scores=selects.map(s=>Number(s.value))
  if(scores.includes(0)||!note.value.trim())throw Error('세 항목의 점수와 피드백을 모두 작성하세요.')
  return{scores,note:note.value.trim()}
 }
}
function appealList(rows){
 if(!rows.length)return
 const box=el(panel,'div','','guide')
 el(box,'h3','내가 검토할 이의 제기 '+rows.filter(r=>r.state==='검토 중').length+'건')
 for(const a of rows){
  const d=el(box,'details'), body=(el(d,'summary','['+a.state+'] '+a.name+' ('+a.number+') · '+a.cycle+(a.due?(a.late?' · ⚠ 답변 기한 지남 ':' · 답변 기한 ')+day(a.due):'')),el(d,'div'))
  let loaded=false
  d.ontoggle=async()=>{
   if(!d.open||loaded)return
   loaded=true
   try{appealDetail(body,await api('/appeal/view',{id:a.id}))}
   catch(e){loaded=false;d.open=false;errorBox.textContent=e.message}
  }
 }
}
function appealDetail(body,a){
 const last=a.versions[0]
 el(body,'b','직원이 제기한 내용')
 el(body,'div',a.reason,'answer')
 report(body,a.answers,last,false,a.evidence)
 history(body,a.versions)
 if(a.answer)el(body,'p','답변 · '+a.answer)
 if(a.state!=='검토 중')return
 el(body,'h2','검토 결과')
 const answer=field(body,'직원에게 보낼 답변','textarea')
 answer.rows=3
 answer.maxLength=1500
 el(body,'p','인용하려면 아래 점수나 의견을 고친 뒤 인용을 누르세요. 결과는 다시 바꿀 수 없습니다.')
 const read=scoring(body,last), row=el(body,'div','','row')
 const send=async accept=>{
  if(answer.value.trim().length<10)throw Error('직원에게 보낼 답변을 10자 이상 적어 주세요.')
  const change=accept?read():{}
  if(!confirm(accept?'이의를 받아들이고 결과를 고칠까요?':'이의를 기각하고 기존 결과를 유지할까요?'))return
  await api('/appeal/resolve',{id:a.id,accept,answer:answer.value,...change})
  await list()
 }
 button(row,'기각 · 결과 유지',()=>send(false))
 button(row,'인용 · 결과 정정',()=>send(true),true)
}
const failed=e=>errorBox.textContent=e.message
if(location.pathname==='/operator')evaluator(true).catch(failed)
else if(location.pathname==='/')employee(true).catch(failed)

function reference(parent,c){
 const d=el(parent,'details')
 el(d,'summary','§ '+c.section+' · '+c.title)
 el(d,'p',c.quote)
 return d
}
const CRITERIA_DOC={title:'평가 기준 RAG · 질문하기 / 전체 보기',ask:'/guide',all:'/rubric',button:'전체 기준 보기',hint:'예) 협업은 어떻게 평가하나요?',filter:'예) 점수, 협업'}
function guide(parent,i,input,doc=CRITERIA_DOC){
 const box=el(parent,'details','','guide')
 el(box,'summary',doc.title)
 const query=field(box,'검색할 질문')
 query.placeholder=doc.hint
 query.maxLength=500
 const row=el(box,'div','','row')
 const output=el(box,'div')
 output.setAttribute('aria-live','polite')
 let request=0
 async function search(q){
  if(!q.trim())throw Error('질문을 입력해 주세요.')
  const id=++request
  const r=await api(doc.ask,{query:q})
  if(id!==request)return
  output.replaceChildren()
  el(output,'small',r.document+' · v'+r.revision)
  el(output,'p',r.answer)
  r.citations.forEach(c=>reference(output,c))
 }
 const go=button(row,'질문하기',()=>search(query.value),true)
 button(row,doc.button,async()=>{
  const id=++request
  const full=await api(doc.all)
  if(id!==request)return
  output.replaceChildren()
  el(output,'small',full.name+' · v'+full.revision)
  const filter=field(output,'제목과 본문에서 찾기')
  filter.placeholder=doc.filter
  const count=el(output,'b')
  const list=el(output,'div')
  filter.oninput=()=>{
   const normalize=t=>t.normalize('NFC').toLowerCase().replace(/\s/g,'')
   const hits=full.sections.filter(c=>normalize(c.title+c.quote).includes(normalize(filter.value)))
   count.textContent=hits.length+' / '+full.sections.length+'개 조항'
   list.replaceChildren()
   for(const c of hits)reference(list,c)
  }
  filter.oninput()
 })
 query.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)go.click()}
 if(i>=3)button(row,'내 답변 관련 기준 찾기',()=>search(questions[i][0]+' '+input.value.slice(0,350)))
}
async function reviewPolicy(parent,submit){
 submit.disabled=true
 try{
  const doc=await api('/rubric')
  const d=el(parent,'details')
  el(d,'summary','적용 기준 · '+doc.name+' · v'+doc.revision)
  el(d,'p',doc.body)
  submit.dataset.revision=doc.revision
  submit.disabled=false
 }catch(e){
  parent.replaceChildren()
  button(parent,'기준 다시 불러오기',()=>{parent.replaceChildren();return reviewPolicy(parent,submit)})
  errorBox.textContent=e.message
 }
}
async function editor(parent,kind='rubric'){
 const rules=kind==='handbook', label=rules?'내부 규정 관리 · v':'평가 기준 관리 · v'
 const doc=await api(rules?'/handbook/data':'/rubric/latest')
 if(!parent.isConnected)return
 const d=el(parent,'details','','guide')
 el(d,'summary',label+doc.revision)
 el(d,'p',rules?'저장 즉시 내부 규정 탭에서 직원 전체에 공개됩니다. 개인 정보와 비공개 자료는 제외하세요.':'승인된 공통 평가 기준만 등록하세요. 개인 정보와 비공개 자료는 제외하세요. 기간을 정한 회차는 만들 때의 기준을 유지하며, 제출이 없으면 회차 수정에서 최신 기준으로 바꿀 수 있습니다.')
 const name=field(d,'문서명')
 name.value=doc.name
 name.maxLength=80
 const body=field(d,'기준 문서 · # 제목 다음 줄에 본문을 입력하세요','textarea')
 body.rows=12
 body.maxLength=20000
 body.value=doc.body
 button(d,'새 버전으로 공개',async()=>{
  if(!confirm('이 문서를 새 버전으로 공개할까요?'))return
  const res=await api(rules?'/admin/handbook':'/rubric',{name:name.value,body:body.value,revision:doc.revision})
  doc.revision=res.revision
  d.firstChild.textContent=label+doc.revision
  d.open=false
  el(parent,'p','v'+doc.revision+' 공개 완료')
 },true)
}

function aiOverview(parent,company){
 const box=el(parent,'div','','overview')
 el(box,'h3','AI 평가 통계 · '+(company?'전체':'담당 직원'))
 const row=el(box,'div','','fields')
 const start=field(row,'시작일'),end=field(row,'종료일')
 start.type=end.type='date'
 start.value=year+(half?'-01-01':'-07-01')
 end.value=year+(half?'-06-30':'-12-31')
 const output=el(box,'div')
 let seq=0
 async function show(){
  const ticket=++seq
  output.replaceChildren()
  if(!start.value||!end.value||start.value>end.value){
   el(output,'p','시작일과 종료일을 확인해 주세요.')
   return
  }
  const a=await api('/ai/stats',{start:start.value,end:end.value,company})
  if(seq!==ticket)return
  tiles(output,[['세 항목 충족',a.ready+'명'],['일부만 충족',a.partial+'명'],['자료 부족',(a.assigned-a.ready-a.partial)+'명'],['확정',a.confirmed+'명']])
  const pair=el(output,'div','','fields')
  const labels=['업무 성과','출퇴근','AI 활용']
  bars(pair,'자료 충족 인원 · 총 '+a.assigned+'명',labels.map((t,i)=>[t,a.coverage[i]]),a.assigned,n=>n+'명')
  const rates=['목표 달성률','정시 출퇴근율','AI 사용일 비율']
  bars(pair,'원자료 · 직원별 비율 평균',rates.map((t,i)=>[t,a.metrics[i]]),Math.max(100,...a.metrics),v=>v===null?'–':score(v)+'%')
  if(a.average!==null)bars(output,'확정 평균 '+score(a.average)+' / 5',labels.map((t,i)=>[t,a.criteria[i]]),5,score)
  else el(output,'p',a.confirmed?'전체 평균은 확정 직원 3명부터 표시합니다.':'이 기간에 확정된 평가가 없습니다.')
  el(output,'p','현재 배정된 직원 중 성과 지표 1개 이상, 출퇴근과 AI 사용 기록은 각각 5일 이상이면 해당 항목을 계산합니다. 확정 통계는 선택 기간과 일치하는 직원별 마지막 결과만 집계합니다.')
 }
 start.onchange=end.onchange=()=>show().catch(failed)
 show().catch(failed)
}
