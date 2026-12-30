// Exercise only the matching synthetic page for each query. The actual
// reader performs its initial standard search across the entire document.
// This function runs inside the browser via Playwright's page.evaluate.
module.exports = async function checkExcerpts({batch, fixtures}) {
  const norm = s=>s.normalize("NFC").replace(/\s/gu,"");
  for (const {language,page,expected} of batch) {
    const fig=document.getElementById("orig-"+page);
    for (const [word,printed,approximate] of fixtures[language]||[]) {
      if (!norm(expected).includes(norm(printed))) throw Error(language+" missing source: "+printed);
      const q=PR.searchText(word).trim();
      let hits=await PR.pdfFind.search([fig],q,()=>false);
      if (!hits.length && PR.canTryPlainWord(q)) hits=await PR.pdfFind.search([fig],q,()=>false,true);
      if(!hits.length || !!hits[0].plain!==!!approximate) throw Error(language+" matching: "+word);
      PR.pdfFind.paint(q,hits[0],false);
      const spans=fig.querySelectorAll(".pdf-find-active");
      if(!spans.length) throw Error(language+" no painted glyphs: "+word);
      const range=document.createRange(), selection=getSelection();
      range.setStartBefore(spans[0]);
      range.setEndAfter(spans[spans.length-1]);
      const original=range.toString();
      if(norm(original)!==norm(printed)) throw Error(language+" found "+original+" instead of "+printed);
      if([...range.cloneContents().querySelectorAll("span")].some(s=>!s.classList.contains("pdf-find-active")))
        throw Error(language+" gap in match: "+word);
      selection.removeAllRanges();
      selection.addRange(range);
      const data=new DataTransfer();
      const event=new ClipboardEvent("copy",{clipboardData:data,bubbles:true,cancelable:true});
      document.dispatchEvent(event);
      if(!event.defaultPrevented || data.getData("text/plain")!==printed)
        throw Error(language+" did not recover the printed excerpt: "+word);
      PR.pdfFind.paint("",null,false);
      // Once search closes, the same selection copies with physical line
      // breaks. Do not silently merge unrelated paragraphs or table rows.
      const unmarked=new DataTransfer();
      document.dispatchEvent(new ClipboardEvent("copy",{clipboardData:unmarked,bubbles:true,cancelable:true}));
      selection.removeAllRanges();
      if(unmarked.getData("text/plain")!==original.replace(/\r\n?/g,"\n"))
        throw Error(language+" changed outside search: "+word);
    }
  }
};
