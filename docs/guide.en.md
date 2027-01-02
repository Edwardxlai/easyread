# EasyRead user guide

[Project home](../README.en.md) · [简体中文](guide.md)

> **Choose your reading language.** Translate papers into **Simplified or Traditional Chinese, English, Japanese, Korean, Spanish, French, German or Italian** (English is for papers written in other languages, such as German or French). Choose a language when importing, or set your default in Settings → Reading → Translate papers into (initially Chinese). The interface supports **English, Chinese and Korean**, independently of the translation language. You can also choose "Read the English original" on import and use the layout, highlights, notes and Ask AI without translating.

<p align="center"><img src="images/en/japanese.png" width="860" alt="Japanese abstract alongside the original English PDF"></p>

## How it differs from "throw the PDF into a translator"

- **Reads like a typeset book.** Serif body text, comfortable line length and spacing. Equations are re-rendered with KaTeX, tables become clean three-line tables, references stay in the original, and bold and italic in the original carry over to the translation. One click in the top bar for dark mode.
- **The original is always right there.** Toggle "bilingual" to show the English under each paragraph. Open the original page on the right: it follows your reading position and draws a box around the paragraph you're on.
- **Find text in a paper.** Press Ctrl / ⌘ + F to search both the original and the translation, with a match count and highlighted results. Enter / Shift + Enter moves to the next / previous match.
- **Translation and commentary are kept apart.** The main text is only the faithful translation. AI explanations and answers go in the margin, so you always know what the paper actually says.
- **Jump to a question.** After your second question, each short line on the right of the Ask AI panel represents one question. Hover to preview its number and text, then click to jump. On a touchscreen, tap to preview and tap again to jump.
- **Ask AI while you read.** A chat panel with streaming answers. Quote several paragraphs at once (drag selected text into the input). Ask "how do the equations I highlighted in red relate?" and it finds your red highlights. Multiple chats, each with its own model: Claude, GPT (Codex), DeepSeek, Qwen, local Ollama… Click “Copy” under an answer. A checkmark and “Copied” appear on the button when the answer is on your clipboard. “Pin to margin” saves the question and answer beside the first paragraph you quoted, or at the start of the paper if you quoted none. Find saved answers under Notes → Annotations → AI. Pasted LaTeX equations render inside the input. Click an equation to edit its source in place. Clicking elsewhere restores rendering; invalid LaTeX stays visible as muted source text for further editing. Select text in an AI answer and choose “Quote and ask” to add a removable reference chip above the input while keeping your draft.
- **Resume reading a chat.** Ask AI remembers the last chat for each paper and your place in each chat on this device. Scrolling stops when your question reaches the top or you scroll manually. Finishing an answer, quoting it or removing a quote also leaves your place intact.
- **Annotate.** Four highlighter colors or underline, notes, questions. Send a question to AI with one click, or ask it to comment on a note. The notes panel collects annotations in reading order; filter and scroll through them. Clicking a card jumps to the passage; use Edit to change the note. Attach figures and tables by choosing thumbnails or dragging them from the paper, then expand them or edit their names. Hover over figure and table references in the text to preview them. Export selected annotations to Markdown (Obsidian, Notion).
- **Keep a paper note.** Press M in the reader and select Paper notes. Use Edit note for formatted writing or Markdown source to edit the same content. The source toolbar can mark selected text as bold or format lines as headings and lists. The status below the editor shows when your changes have been saved. With a chat model configured, choose Draft with AI in an empty note, review the result, then choose Insert draft. For an existing note, you can ask for feedback or a revision.
- **Edit the translation.** Double-click a paragraph to edit it; change a term in the glossary and it's replaced everywhere.
- **Not just arXiv.** Drop in any PDF, or paste an arXiv ID, DOI, paper title or paper page (OpenReview, ACL, NeurIPS, bioRxiv, PMC, journal sites). It finds the open PDF and fills in authors, year and venue.
- **Import a local PDF with an agent.** `easyread agent import paper.pdf` prepares the pages and extracts text locally by default, without contacting external services or starting a translation. Add `--lookup-metadata` to allow online lookup of authors, year and other details using a DOI or arXiv ID from the first page. This option applies only to local PDFs. Passing a DOI or arXiv ID directly still downloads the paper online.
- **Move over from Zotero.** In the import dialog, "Move your whole Zotero library" finds your Zotero data folder and brings over every paper with a PDF, along with its collections (nested ones stay nested), title, authors, year, venue, DOI and abstract. It only reads a copy of the Zotero database and never changes Zotero; you can run it again later. "Import a whole folder" does the same for a folder of PDFs: subfolders become nested folders in the library. Both run in the background and can be stopped; nothing is translated until you ask.
- **Categories, local folder sync, and auto-translate.** The library uses unified **Categories** (up to two levels, with drag-and-drop reordering and nesting). Click **+** next to **Categories** in the sidebar to create a category, or open any category's **⋯** menu to optionally link a local folder and enable **Auto-translate on add**. Ordinary categories show a tag icon, while categories linked to a local folder show a folder icon and sync PDFs plus first-level subfolders while EasyRead runs. When **Auto-translate on add** is enabled, untranslated papers dragged in, imported inside the category, or newly synced from disk start translating automatically (files already on disk when turned on are only imported). Active settings appear as a status pill beside the category title, and the right-hand paper details show only the paper's assigned category chips with a lightweight **+ Add category** menu.
- **Ask AI templates.** Choose an answer template next to the question box. New chats use the standard answer, which keeps simple answers brief and uses the paper to explain how a method works or under what conditions an experiment supports a conclusion. In **Manage templates**, the list marks the current selection and the default for new chats. Open a built-in to read its instructions, then choose **Use as a starting point** to make an editable copy, or start with a blank template. Select one of your templates there to edit or delete it. Saved templates are available in any paper.
- **Codex model list.** Editing a Codex model shows the local CLI version. **Rescan** queries that CLI for available models. You can also pin the configured default model by name.
- **Library font size.** Open **Aa** in the library toolbar and use − / + for five percentage points at a time, or enter a percentage and press Enter. Dragging the slider applies the change on release. Select **Reset** to return to 100%. The browser remembers the library text size. On desktop the button and zoom shortcuts share the same window scale.
- **Reader typography.** Open **Aa** in a paper to adjust font size, line width or line spacing. Use − / + beside each slider, or edit the value on its right and press Enter. While dragging, the number previews the change. Release the slider to reflow the text.
- **Back and forward.** After jumping to a distant heading or citation, use Back in your browser or the return button at the bottom left to return to your reading position. Use Forward to revisit the target. The Back and Forward buttons on a mouse work too. Both directions scroll just like a jump from the outline. With reduced motion enabled, all three jumps are instant.
- **Right-click menu.** Right-click a figure or table to copy or save it. Right-click text or a caption and open Copy to choose the translation, English original or paragraph link. Open Note to add a note or record a question.
- **Automatic import.** Under “Import a whole folder”, select a directory, turn on “Automatically import new PDFs” and choose Import. For an empty folder, choose “Enable automatic import”. To link files in place, expand “More options”. While EasyRead is running, completed PDFs appear in the existing categories. Select the folder again to stop automatic import.
- **Side-by-side reading.** Open the arrow beside Bilingual and select Side by side. The language you put first appears on the left. Each pair of paragraphs scrolls together. When the sidebar or a larger font leaves too little space, paragraphs stack until there is room again. Choose Stacked to return to the default layout.
- **Reading font.** In Aa or Settings → Reading, open Font and type to search installed fonts. Serif is the default. Serif and Sans-serif appear first. The text, tables, notes and Ask AI use that font. Code keeps its monospace font.
- **Add a cited paper.** Choose **Add to library** below a reference, then **Add only** or **Add and translate**. EasyRead uses its link, DOI or arXiv identifier, or looks for a matching title. If the PDF is unavailable, enter a link or choose a local PDF. Select the reference number to return to a citing passage.
- **Paper actions.** Right-click a paper and choose **Add to category…** to select a category. **More** contains reading status, export and trash.
- **A library of your own.** Pin papers and categories, create categories and drag papers into them, nest categories up to two levels (right-click → "New subcategory…"; a parent category lists everything inside it), recent reads, search, unread / reading / done, stars, reading progress, copy citation (GB/T 7714, APA, BibTeX), export a single-file offline HTML to share, "Export for phone" (read-only and small, open it in a phone browser), or "Export EPUB (e-reader)" (including translation, original text, figures, highlights, and notes). Deleted papers go to a trash you can restore from. Custom keyboard shortcuts.
- **Export EPUB.** Right-click a paper and choose “Export & cite… → Export EPUB (e-reader)” or use the reader’s About menu. Equations are embedded as vector images. Unsupported expressions retain their original LaTeX. The file includes highlights, annotations, AI discussions and paper notes, so check these before sharing.
- **Cloud library and batch citations.** Move your library to another drive or a synced folder in Settings → Cloud library; your cloud drive client handles syncing. Copy or save citations for a paper list or folder in GB/T 7714, APA or BibTeX.
- **ASD-STE100 Chinese answers.** Choose this answer style in Ask AI for concise Chinese explanations that retain technical terms, equations and conditions. It borrows writing principles from the English standard; it does not certify Chinese answers as compliant.
- **Close reading answers.** The third answer style in Ask AI, for when you want to know why the authors did something and how far a result really holds: it reconstructs the problem they set out to solve, separates load-bearing design from decoration, works key formulas through with concrete numbers, and checks reported numbers and baseline conditions. Anything the paper does not report is called out rather than filled in. Like the concise style, it sends the whole paper as context and uses more quota.
- **Know what you're spending.** Every translation and every AI answer records its token usage; with a Claude subscription you also see how much of the 5-hour / 7-day quota is used and when it resets.
- **Doesn't lose your work.** Every edit is saved in the browser first and only cleared once the local server confirms it's on disk. If a re-translation touches a paragraph you edited, you get a notice, not an overwrite.

<p align="center"><img src="images/en/chat.png" width="860" alt="Ask AI while reading"></p>

<p align="center"><img src="images/en/library.png" width="860" alt="Library"></p>

## Pick your translation model

| Engine | What you need | Notes |
|---|---|---|
| **Claude Code** (recommended) | [Claude Code](https://docs.claude.com/en/docs/claude-code/setup) installed and logged in | No API key, uses your subscription. Looks at the page image to check equations. Best quality |
| **Codex CLI** | [Codex](https://github.com/openai/codex) installed and logged in | No API key, uses your ChatGPT account |
| **CodeBuddy CLI** | Install and sign in using the [official CLI docs](https://www.codebuddy.cn/docs/cli/headless); your account needs CLI access | No API key. Type the model name, or leave it empty for the CLI default. [The current free trial does not include CLI access](https://www.codebuddy.cn/docs/workbuddy/Pricing); credits are shared with WorkBuddy on the same account |
| **ZCode CLI (experimental)** | Install and sign in using the [official CLI guide](https://github.com/zai-org/ZCode/tree/main/apps/zcode-cli/docs/usage), with `zcode` available on PATH | Reuses the local login and model settings. Supports translation, Ask AI and image attachments when the selected model supports them. Real-account calls still need verification |
| **Grok Build / Antigravity CLI / Cursor CLI** | [Grok Build](https://x.ai/cli), [Antigravity CLI](https://antigravity.google/docs/cli) or [Cursor CLI](https://cursor.com/docs/cli/installation) installed and logged in | No API key, uses that subscription. Type the model name, or leave it empty for the CLI's default |
| **API · China**: DeepSeek / Zhipu / Alibaba Bailian (Qwen) / Kimi / SiliconFlow / ModelScope | API key | Zhipu GLM-4.7-Flash and SiliconFlow small models are free; DeepSeek costs cents per paper |
| **API · International**: OpenAI / Anthropic / Gemini / OpenRouter / Groq / Cerebras | API key | Gemini, OpenRouter, Groq, Cerebras have free tiers |
| **API · Local**: Ollama / LM Studio | [Ollama](https://ollama.com) or [LM Studio](https://lmstudio.ai) | Fully offline. qwen3.5:9b recommended (4b for small GPUs) |
| **API · Custom endpoint**: any OpenAI-compatible API or relay | URL + key | Both Chat Completions and Responses formats; save named endpoints for reuse, with a separate key for each URL; "Fetch model list" pulls model names from the endpoint |

Settings auto-detect what's installed; "Test one sentence" tells you right away whether an engine works. If a translation finishes with some pages missing, select the paper in the library. The Translation panel groups failed pages by reason, such as a network error or an exhausted quota. You can retry just those pages in one click.

When a sentence crosses a batch boundary, the first batch finishes it and the second starts at the next sentence, even in the same paragraph. EasyRead saves both pages before checking the boundary. A confirmed omission requests just the missing sentence. If quota runs out during this step, select **Retry boundary sentences only** when it resets. Ambiguous layouts can leave a note beside the text for comparison with the PDF.

Papers are translated one at a time by default, with parallel batches still available within each paper. In Settings → Models → Translation, choose 1–4 concurrent papers and restart EasyRead to apply. Paper concurrency multiplies batch concurrency, increasing memory use and the risk of model rate limits; keeping the default of one paper is recommended. See the [configuration notes](paper-concurrency.md).

### Zoom and translate figures

Click a figure in the paper or sidebar to zoom. EasyRead renders the original at higher resolution from the PDF when available. Photos retain their original level of detail. Offline HTML uses the saved images.

Right-click a figure and choose **Translate image**. By default, translated text appears below figures. Translating one image leaves this preference unchanged. EasyRead replaces labels in the original figure when possible. If the words are only pixels and Claude Code translates your papers, Claude reads and locates them, and EasyRead swaps the text while leaving lines and shapes untouched. If neither works, it uses AI image generation. Redrawing may change details. In the enlarged view, hold Space to check the original and release to return to the translation at the same zoom and position. Saved images also work in offline HTML.

The default image service uses Codex subscription quota. You need a Codex CLI with built-in image generation and a ChatGPT login. You can configure a separately billed image API in Settings. EasyRead never switches to a paid API automatically.

Without a Codex subscription, choose **Claude Code** under Settings → Models → Translation → AI image generation. Claude edits the figure with its own script, checks the result enlarged and fixes it. It can handle slanted text, takes about a minute per figure, and uses much more quota than the earlier steps. It uses the same Claude model as the text translation. Choose Sonnet or a stronger model, because Haiku often leaves old letters or cuts lines. Its commands run only in Claude Code's sandbox, without network access. By default they cannot read the rest of your home folder either, but folders that you allow in your own Claude Code settings stay open to them. This works on macOS and on Linux with `bubblewrap` and `socat` installed. Native Windows has no sandbox and is not supported. With the desktop installer, your computer also needs image tools such as Python with Pillow.

For all figures in future papers, select **Translate figures automatically** in Settings → Models → Translation. For an existing paper, use the action below the paper title to fill in missing or outdated images without translating the paper again. Failed attempts keep the previous content. You can retry just the failed figures. Turning off generation keeps existing images.

## Install

**Easiest: download the installer** (no Python needed). From [Releases](https://github.com/Edwardxlai/easyread/releases/latest):

- **Windows**: `EasyRead-Setup-x.x.x.exe`. It is not code-signed; if SmartScreen says "Windows protected your PC", click "More info → Run anyway".
- **macOS** (Apple silicon): `EasyRead-x.x.x-arm64.dmg`, drag EasyRead into Applications. If macOS blocks the first launch, follow the matching instructions below.
- **Linux**: download `EasyRead-x.x.x.AppImage`, make it executable with `chmod +x`, and run it. If the release includes `EasyRead-x.x.x.deb`, you can open it with your Debian or Ubuntu software installer or run `sudo apt install ./EasyRead-x.x.x.deb` in a terminal.

Where papers and settings live: the Windows installer keeps them in a `data` folder inside the install directory (kept on updates and uninstall); macOS and Linux use the `EasyRead` folder in your home directory (same place as the pip install). Reinstalling keeps them. If you set the `EASYREAD_HOME` environment variable, the desktop app uses that directory and skips automatic migration of the old Windows data folder.

Updating: the Windows and macOS apps and a directly launched Linux AppImage update in-app. When a new version is out the top bar shows it (or check from the question mark at top right); click "Update", let it download in the background, then click "Update and restart". For the Linux `.deb` package, download and install the newer `.deb` from Releases. An extracted AppImage or a source install downloads the new version from Releases. macOS and Linux users on 1.3.2 or earlier need to download 1.3.3 manually once; on macOS, keep EasyRead in Applications for in-app updates to work.

If the GitHub API is unavailable, EasyRead checks the version on the [official releases page](https://github.com/Edwardxlai/easyread/releases/latest). Release notes may be missing in the app. Open that page to read them or download the installer.

### First launch on macOS

1. **“Developer cannot be verified” or “Apple cannot check it for malicious software”**: click **Done** (not **Move to Trash**), open **System Settings → Privacy & Security**, scroll down to the security message, and click **Open Anyway**. Click **Open** in the confirmation dialog, then enter your login password or use Touch ID when prompted.
2. **“EasyRead is damaged and can’t be opened”**: download it again from the [official EasyRead Releases](https://github.com/Edwardxlai/easyread/releases/latest) and drag the app into Applications. This warning can also mean the file is damaged or has been modified; it does not identify the cause by itself. Only after confirming that your copy came from that official repository and that you trust it, run the following in **Terminal**, then open EasyRead again. This removes the quarantine attribute; it does not repair a damaged file.

   ```bash
   xattr -dr com.apple.quarantine /Applications/EasyRead.app
   ```

3. **Why verification may fail**: the macOS package is signed with the project's own self-signed certificate (so in-app updates work), not an Apple developer certificate, and is not notarized, so macOS may block it. The code is open source; you can also [run from source](#run-from-source).

If macOS says the app **“will damage your computer”**, or explicitly detects malware and asks you to move it to the Trash, stop the installation and do not use the steps above to bypass the warning. Follow [Apple’s official guidance](https://support.apple.com/en-us/102445).

<a id="run-from-source"></a>

**Or run from source** (needs Python 3.10+): download the latest zip from [Releases](https://github.com/Edwardxlai/easyread/releases/latest) and unzip it (or `git clone` this repo).

**Windows**: double-click `start.cmd`. The first run sets up the environment (about a minute); after that it opens right away.

**macOS / Linux**: in the unzipped folder, run

```bash
./start.sh
```

When started this way, the background service quits on its own about 15 seconds after you close every EasyRead page in the browser; if a translation is still running, it waits until that finishes.

**Or with pip** (data goes to `~/EasyRead`):

```bash
pip install git+https://github.com/Edwardxlai/easyread
easyread
```

Your browser opens `http://127.0.0.1:8765`. The server only listens on localhost.

## Usage

**Read the PDF beside your notes.** Open the sidebar and use **+** to add Notes. To read the PDF on the left and the translation on the right, open **Aa** in the toolbar and set **Sidebar position** to **Left**. Drag the edge facing the text to adjust the width. Choose **Split side by side** under **+**, or drop the Notes tab on the right edge. Drag the divider to resize the panes. Drop a tab near the top or bottom to stack panes. Close the sidebar to resume reading.

**Copy or save a figure or table.** Right-click an original or translated image in the text or sidebar to copy it or save a PNG. Right-click a table to copy its cells into a spreadsheet or save a TSV file.

With PDF follow enabled, scroll either the translation or the PDF. Both panes highlight the passage at the center of the pane you scroll, and the PDF tracks progress within the translated passage, keeping the whole highlight comfortably in view for shorter passages. For taller highlights it follows the lines you are reading near the middle of the panel. Scrolling the PDF brings the matching passage into view in the text.

**Zoom the desktop app.** Use Ctrl with `+`, `-`, or `0` to enlarge, shrink, or reset the entire window, including the library and sidebar. On macOS, use ⌘.

**Search across papers.** Open **Side panel**, choose **+ → Ask AI**, then select **Sources** in the composer. The default is the current paper. Choose **Select manually** to see paper titles grouped by category. Check individual papers or a whole category, or search by title or category. Selecting sources uses no model calls. Sending a question retrieves up to eight passages from the selected papers. Select a numbered citation to open its paragraph.

Right-click a category in the sidebar to rename it. While the papers are being updated, you can expand or collapse other categories in this window or another library window.

**File papers.** Enable **Suggest categories after translation** in Settings → Reading to use one extra translation-model call per paper. The library collects suggestions as they arrive in one window. Each paper shows the proposed existing or new categories and reasons. Edit names, confirm or skip each paper, or choose Later and reopen Category suggestions. For single-paper suggestions, open the **⋯** menu in the paper details and choose **Add to collection… → Suggest categories**.

**Smart classification.** Open it from a paper’s details or under **Add to collection…** in its context menu to use that paper, or use Smart classification on the library page to choose a paper by its original or translated title. Select **Find** and keep reading. Your default Q&A model compares titles and abstracts, using your note as the criterion if provided. Reopen **Smart classification**, expand the paper under **Recent searches**, adjust the selected papers, then accept the suggested category, pick an existing one, or select **＋ New category…** to enter a name. Older searches can request a suggestion with **Suggest a category**. Select **File** to add the seed and selected papers together. The number next to **Smart classification** counts outstanding searches. Use the trash icon beside a search to delete its record.

**Web articles and deployment.** Paste a blog URL to read, annotate and export the archived page. For articles hosted in a static Hugging Face Space, paste the Space's share link. Dynamic pages need Chrome or Edge. [Web article details](web-articles.md). Deployments can set `EASYREAD_TARGET=zh-Hant` to default to Traditional Chinese. A saved language preference takes precedence.

In a saved web article, Bilingual view keeps each paragraph's source text and translation together on separate lines. You can select or copy a sentence across bold text and links in either language, including in exported offline HTML.

On desktop, **Web layout** opens recognized interactive articles in place. Use the existing **Original**, **Translation** and **Bilingual** controls while operating the original charts. Click **Web layout** again to enable this for an older article. Translation and Bilingual automatically translate visible buttons, chart labels and newly opened popups. Saved translations work offline. New labels use the configured translation engine.

Select text in interactive Web layout to highlight or underline it in four colors, add a note or question, quote it in a paper note, translate it, ask AI, or copy it. Select text within one translated paragraph to see its original.

1. Open Settings (top right) → Model: add the models you want and choose "Use for translation" on one card. Models for translation and Ask AI are managed on the same page.
2. Drag a PDF into the window, or paste an arXiv ID, arXiv / OpenReview link or a direct PDF link (`Ctrl+V` on the library page works too). For long papers you can translate just the main text, or a page range such as pages 5–12. You can also pick the model and target language for this import, or choose "Read the English original" to lay out the paper without translating; use "Translate to…" any time later. Whole-paper jobs above 60 pages ask for confirmation by default; change the limit in Settings → Model.
3. Translation runs in the background page by page. Translated parts are readable immediately; untranslated pages show the original. Importing more than 5 PDFs at once asks before translating them all (the default is "Import only"); "Stop translation" at the top of the list stops every running job and keeps what is already translated.
4. Click a paragraph for its action bar; select text to highlight, note or ask. Shortcuts are listed and editable under Settings → Shortcuts; the question mark at top right has help and updates.

## Reading with an AI agent

EasyRead ships with a CLI, so agents like Claude Code or Codex can read your notes and questions in a conversation, write answers next to the right paragraphs, or translate / re-translate pages themselves. The skill is in [`skill/paper-reading/SKILL.md`](../skill/paper-reading/SKILL.md); put that folder in `~/.claude/skills/` or `~/.codex/skills/`.

To have an agent explain a paper in depth rather than only translate it — reconstruct where the authors actually started, make the key formulas concrete enough to work through by hand, then check where the conclusions stop holding — use [`skill/paper-xray/SKILL.md`](../skill/paper-xray/SKILL.md). It reads the same `library/<ID>/` and writes its findings as discussion entries anchored to the paragraphs they belong to.

For external agents that use the structured JSON CLI to import papers, preview and queue selected pages, inspect translation progress, read scoped text or notes, append guarded discussions, and organize categories, use [`skill/paper-research/SKILL.md`](../skill/paper-research/SKILL.md) with `easyread agent`; `easyread agent status ID --progress` reports the current phase, active pages, model-wait state, and elapsed seconds for background PDF translation jobs in read-only mode (see `easyread agent --help`).

By default, `paper-research` skips private margin notes. You can save one public summary per paper. Other agents can read it too. Summaries based on notes, personal edits, or other private material stay in the conversation. Earlier summaries remain in discussions and require separate permission to read. You can still save a new public summary for those papers.

```bash
easyread list                          # list the library
easyread import paper.pdf              # or an arXiv ID / link
easyread status ID                     # progress, your edits, notes, open questions
easyread discuss ID --from answers.json   # write discussion into the margin
easyread export ID                     # export single-file offline HTML
```

The `easyread discuss ID --from answers.json` command above stays the same. An external agent with permission to append a discussion first reads the evidence with `easyread agent read ID --consistent`. To save a summary, run `easyread agent discuss ID --action summary`. Use `--action reply` to answer a question or `--action suggest` to suggest a translation change. Add `--private` for replies and suggestions.

Send one JSON object on standard input with the text in `body`. Copy the complete `data.guard` objects for the 1–8 distinct scopes used as evidence into the `guards` array. See `easyread agent discuss --help` for the scopes and fields each action requires. If a job is busy or the evidence has changed, nothing is appended. Check the job status and reread the relevant material before proceeding.

See `easyread --help` for all commands and [docs/data-format.md](data-format.md) for the data format.

### Organize categories in a conversation

With EasyRead open on the target library and [`paper-research`](../skill/paper-research/SKILL.md) enabled, try asking:

> Only look at uncategorized PDFs and Alignment/DPO. Add papers that study preference optimization directly. Leave evaluation-only papers alone. Show me the list first.

The agent starts with titles and asks for permission before checking existing text or page snippets. Category names may reveal private projects, so reading the full tree requires separate permission. You can stop at suggestions or remove papers from the list. Every change requires a new preview. Review titles, IDs, membership changes and any categories to create before confirming. Organization never starts translation. Folder-managed categories are read-only. An addition that would trigger automatic translation on the category or its parent is blocked.

Adding a paper keeps its other categories. Moving removes only the specified direct membership. A paper still in a child category remains visible in its parent. Renaming, changing a parent and deleting an empty category each require a separate preview and confirmation. Refresh before editing after a conflict with another window.

If submission stops, completed changes remain. Check uncertain outcomes before taking further action. Do not resend the batch. After an interrupted structural change, reopening the same library checks the confirmed scope and pauses further category writes on conflict. To undo confirmed additions, ask to remove just those memberships and review the reverse plan before confirming.

### Let an agent select pages and queue them after your review

`easyread agent translate ID` checks how many pages still need translation, even when EasyRead is closed. If the count exceeds your per-paper limit, translation stops. Review the range in EasyRead. Pages with only the original text laid out count toward the limit.

With `paper-research`, try: “Translate the main text and proofs in these two papers. Skip references-only pages and submission checklists. Add at most 15 new pages. Show me the plan first.” You can also specify nonconsecutive pages. Count from the first page of the PDF, not the printed page numbers. Even a single paper gets a preview. Asking for a plan or a progress update alone never submits work.

**Review the selection.** For prepared PDFs, the agent uses the read-only `easyread agent page-map ID` to inspect headings and snippets from the start and end of each page. It considers neighboring pages and your goal without making a separate translation-model call to classify pages. For each paper, it lists selected, already translated and new pages, explains each skipped range and flags uncertainties. Scans, equations and missing text extraction do not imply a blank page. For example:

| Paper | Selected pages | Skipped | New pages |
| --- | --- | --- | --- |
| A (17 pages) | 1–9 (page 9 has both conclusions and references), 14–16 (proof appendix) | 10–13 references only, 17 submission checklist | 1–3 already translated, so 9 new pages |
| B (8 pages) | 1–6 | 7–8 references only | Page 2 has only the original laid out, so all 6 count |

**Check the limit.** `easyread agent translate-batch --dry-run` checks the plan locally without writing anything or requiring a running server. Of 18 selected pages, 3 won’t be retranslated, leaving at most 15 new pages. A limit of 14 queues neither paper. If you don’t specify a limit, the agent proposes the number of selected pages still missing translations. If all are covered, it just reports coverage. The per-paper limit in Settings also applies to new pages. If a job is queued, running or awaiting confirmation, a previous text translation failed, or a sentence crossing the edge of a selected page still needs checking, resolve that in EasyRead first. A failed check doesn’t submit a subset or split the plan to bypass limits.

**Page selection is not a privacy boundary.** The host model may see snippets from every page. The translation model may see text or images from adjacent pages, and sentence repairs can change saved sentences on those pages. Don’t use this feature if any page must stay out of the model or other pages must remain unchanged. Untranslated reference pages may leave gaps in citation links. The limit counts newly translated text pages, not model calls, tokens or cost. Term checks, reference merging, figure translation and classification may still run or incur charges.

**Confirm before submission.** Submission requires a running EasyRead server for the same library (otherwise it returns `SERVER_UNAVAILABLE` instead of falling back to foreground or whole-paper translation). Once you confirm, the agent runs `easyread agent translate-batch --submit --if-revision PLAN_REV` once with the same plan and preview revision. Any change to papers, order, scope, budget, or revision requires a fresh preview and confirmation.

**Queued doesn’t mean translated.** The agent submits papers in list order without waiting for each translation to finish. EasyRead can work on 1–4 papers concurrently, with no guarantee of start or finish order. Queued jobs may keep using quota after the conversation ends. One translation failing doesn’t stop the others. An ordinary “translate these papers” request runs serially by default. If you say “don’t start the second if the first fails,” the agent submits one at a time and verifies completion before continuing.

**What if settings change?** EasyRead checks the model, endpoint, figure translation and related settings before starting, when the server restarts and when you confirm a smaller page range. If the settings differ or an older plan lacks a record to check, EasyRead stops that job and shows a notice in the library. Translated pages are kept. Calls before a restart may already have incurred charges. Check coverage, usage and the remaining budget before asking the agent to preview a new plan for your approval. Changing the default language leaves the queued target language intact. Lowering the page limit may still require confirmation.

A rejected or uncertain submission stops further requests without rolling back earlier jobs. If A was queued, B timed out and C wasn’t submitted, the agent reserves B’s budget, doesn’t resend B and doesn’t automatically submit C. To continue, review committed pages and the remaining list, then check and confirm a new plan only for papers known not to have been submitted. A server restart recovers only saved individual jobs. Handle any pending confirmation in EasyRead. Once A’s selected pages and the relevant page boundaries are verified, the report reads “selected 12/12, whole paper 12/17.” The agent won’t claim the entire paper is translated or automatically fill in skipped pages.

## FAQ

**Does it cost anything?** EasyRead is free and open source. Translation uses your own model: Claude Code / Codex use your existing subscription, local and free-tier models cost nothing, paid APIs bill per use.

**Where is my data? Is anything uploaded?** By default, files stay on your machine: `data\library\` inside the install folder for the Windows installer (1.3.1 and earlier used `~/EasyRead`; the first launch after upgrading moves it over), `library/` in the project folder when run from source, `~/EasyRead/library/` after pip install. One folder per paper holds the original PDF, page images and JSON files. Settings → Cloud library can move the library to your synced folder; your cloud drive client then handles uploads and syncing. Translation and AI questions send the relevant content to the model you chose.

**Can I read offline or share a paper?** Yes. Right-click a paper and choose **More → Export → Export offline HTML** (or `easyread export ID`) for a single-file web page. The recipient doesn't need EasyRead: double-click to open it in a browser with the translation, equations, page images, your highlights and notes, bilingual view and the original-page panel all working. Page images are embedded, so the file is not small (about 10 MB for a 27-page paper). New highlights made in the offline copy stay in that browser; to bring them back, use "Export my changes" under About in the left drawer and, if you have the EasyRead CLI, run `easyread merge ID --from export.json`.

The Windows desktop app includes its own CLI. Open PowerShell in the installation folder. Use the current library path shown in **Settings → Cloud library**, replace `ID` with the original paper’s folder name, and enter the path to your exported JSON. Run both lines, then reopen the paper to see your notes.

```powershell
$env:EASYREAD_LIBRARY = 'C:\...\library'
.\resources\backend\easyread-backend.exe merge ID --from 'C:\...\export.json'
```

To publish on a site such as GitHub Pages, use `easyread demo ID --out DIR`: images are saved as separate files and loaded on demand, and AI chats are included (read-only).

**Can it translate into languages other than Chinese?** Yes: Simplified and Traditional Chinese, English (for papers written in other languages), Japanese, Korean, Spanish, French, German and Italian are available under Settings → Reading → Translate papers into, and in the import dialog. You can also read the English original. Interface language is independent: choose Chinese, English or Korean under Settings → Reading → Language.

## Development

The reader uses HTML, CSS and JavaScript. After editing the note toolbar source, run `npm run build:editor`. See the [contribution guide](../CONTRIBUTING.md).

```bash
python -m unittest discover tests         # unit tests
node tests/e2e.cjs library/<paper-id>     # browser end-to-end test (needs Playwright and a translated paper)
```

Design notes in [docs/design.md](design.md), changes in [CHANGELOG.md](../CHANGELOG.md) (both in Chinese).

## License

MIT. Math rendering by [KaTeX](https://katex.org) (MIT).

The demo paper is Rafailov et al., *Direct Preference Optimization: Your Language Model is Secretly a Reward Model* ([arXiv:2305.18290](https://arxiv.org/abs/2305.18290), CC BY 4.0). The Chinese translation was generated by EasyRead using Claude; highlights and notes in the demo are examples.

Screenshots use a demonstration library. The Japanese sample translates the abstract; highlights, notes and the English AI answer are illustrative examples.

## Contributors

- [@Wang-auspicious](https://github.com/Wang-auspicious) — Electron desktop packaging and release workflow; the paper-xray deep-reading skill ([#40](https://github.com/Edwardxlai/easyread/pull/40)); the close reading answer style in Ask AI ([#41](https://github.com/Edwardxlai/easyread/pull/41))
- [@bisuwuss-netizen](https://github.com/bisuwuss-netizen) — missing PDF dependency in desktop builds, two-column page locating; Markdown tables and blockquotes in Ask AI and notes; model JSON parsing, academic reading prompts and parallel paper translation ([#64](https://github.com/Edwardxlai/easyread/pull/64), one paper by default, optionally up to four)
- [@MeshedPoto](https://github.com/MeshedPoto) — PDFium errors during parallel translation, cross-column page highlights, macOS desktop reliability, HTTPS certificates and streaming fixes; ASD-STE100 Chinese answers and math rendering in v1.3; figure cropping fixes in v1.3.1 ([#22](https://github.com/Edwardxlai/easyread/pull/22))
- [@Lzy22301093](https://github.com/Lzy22301093) — malformed table validation and rendering resilience ([#17](https://github.com/Edwardxlai/easyread/pull/17))
- [@NGman-s](https://github.com/NGman-s) — pages that only continue the previous paragraph no longer reported as failed translations ([#30](https://github.com/Edwardxlai/easyread/pull/30))
- [@TWwWT1](https://github.com/TWwWT1) — patches for memory blow-up when importing cropped-page PDFs ([#28](https://github.com/Edwardxlai/easyread/issues/28)) and for papers stuck loading on open ([#35](https://github.com/Edwardxlai/easyread/issues/35))
- [@kevin9327](https://github.com/kevin9327) — apostrophes in page metadata no longer truncate titles and author names ([#37](https://github.com/Edwardxlai/easyread/pull/37))
- [@Zhoushuren12](https://github.com/Zhoushuren12) — the library list no longer jumps while refreshing in the background ([#43](https://github.com/Edwardxlai/easyread/pull/43))
- [@02Ychase](https://github.com/02Ychase) — translating papers with code listings no longer fails whole batches ([#44](https://github.com/Edwardxlai/easyread/pull/44)); deleting a paper mid-translation no longer stalls the background queue ([#56](https://github.com/Edwardxlai/easyread/pull/56))
- [@88lin](https://github.com/88lin) — figures display at their size on the original page instead of always filling the column ([#47](https://github.com/Edwardxlai/easyread/pull/47))
