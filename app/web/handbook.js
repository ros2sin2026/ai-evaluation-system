function reader(resume){return signIn('내부 규정 보기',rules,resume===true)}
async function rules(){
 const doc=await api('/handbook/data')
 page('무엇이 궁금하신가요?')
 button(tools,'로그아웃',reader)
 if(!doc.sections.length){
  el(panel,'p','등록된 내부 규정이 없습니다. 관리자 화면의 내부 규정 관리에서 등록할 수 있습니다.')
  return
 }
 // 왼쪽: 조항 목록
 const side=el(steps,'div','','clauses')
 el(side,'h3','조항')
 el(side,'p',doc.name+' · v'+doc.revision)
 const filter=field(side,'제목과 본문에서 찾기')
 const count=el(side,'b'), list=el(side,'div','','clause-list')
 const plain=t=>t.normalize('NFC').toLowerCase().replace(/\s/g,'')
 let shown=new Map()
 filter.oninput=()=>{
  const hits=doc.sections.filter(c=>plain(c.title+c.quote).includes(plain(filter.value)))
  count.textContent=hits.length+' / '+doc.sections.length+'개 조항'
  list.replaceChildren()
  shown=new Map(hits.map(c=>[c.section,reference(list,c)]))
 }
 filter.oninput()
 // 답변의 근거 조항을 왼쪽 목록에서 펼쳐 보여 준다.
 const mark=(sections,move)=>{
  filter.value=''
  filter.oninput()
  const found=sections.map(n=>shown.get(n)).filter(Boolean)
  for(const d of found){d.open=true;d.className='cited'}
  if(found.length)list.scrollTop=found[0].offsetTop-list.offsetTop
  if(found.length&&move)found[0].scrollIntoView({block:'nearest'})
 }

 // 오른쪽: RAG 질문
 const query=field(panel,'내부 규정 RAG에 질문하기')
 query.placeholder='예) 월급은 언제 지급되나요?'
 query.maxLength=500
 const presets=el(panel,'div','','choices')
 const go=button(panel,'질문하기',async()=>{
  if(!query.value.trim())throw Error('질문을 입력해 주세요.')
  const r=await api('/handbook/ask',{query:query.value})
  output.replaceChildren()
  el(output,'div',r.answer,'bubble')
  mark(r.citations.map(c=>c.section),false)
  if(!r.citations.length)return
  el(output,'small','근거 · '+r.document+' · v'+r.revision)
  const links=el(output,'div','','choices')
  for(const c of r.citations)button(links,'§ '+c.section+' · '+c.title,()=>mark([c.section],true))
 },true)
 query.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)go.click()}
 for(const c of ['급여','휴가','재택근무','교육비','출장비','이의 신청'])button(presets,c,()=>{query.value=c;go.click()})
 const output=el(panel,'div')
 output.setAttribute('aria-live','polite')
}
reader(true).catch(failed)
