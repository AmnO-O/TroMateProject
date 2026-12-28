# TroMate — PA5 Testing Slides Oral Script (5 Slides, English)

**Section:** `04 · Quality Assurance & Testing`  
**Speaker:** Cao Quảng Hưng (`24125010` · Quality Assurance & Test Lead)  
**Target Duration:** ~`3:00` total (`0:30 – 0:40` per slide)  
**Style:** Natural, spoken English — avoids raw filenames, code identifiers, and heavy jargon. Deep technical details and coverage gap breakdowns live in [`pa5_testing_qa.md`](./pa5_testing_qa.md).

---

### Slide 12 — Testing Strategy & Pyramid (`0:35`)
> To test TroMate thoroughly without missing real wiring bugs, we built a **three-layer testing pyramid** guided by three simple pillars:
> - **First, Risk-Based Focus:** Because billing mistakes hurt roommate trust immediately, we put the most tests on money calculations, room privacy, and fallback behavior when the AI service is down—while keeping large-scale load testing out of scope for small rooms.
> - **Second, Traceability and Time Control:** Every test traces back to our feature list and test plan using standard black-box techniques like boundary checks and state transitions. And because approval timers normally last days, we made them configurable down to minutes so we can test real waiting flows fast while keeping production locked to real defaults.
> - **Third, our Tooling Stack:** Everything runs with a single command using automated Python and browser testing tools, real PostgreSQL migrations, code coverage tracking, linting, and Jira for defect tracking.

---

### Slide 13 — Unit Agents & Sandwich Integration (`0:40`)
> At the bottom two layers, we kept strict separation so every component gets verified properly.  
> For unit testing, we split the backend into **13 component testing agents**—each responsible for its own piece of the system, measuring coverage only on its own code, blocking any real network call, and checking normal, boundary, and error cases. That gave us **686 unit tests** with **684 passing** and **2 opt-in skipped**.  
> For integration, we used a **Sandwich approach**—combining both directions before connecting the full app:
> - **Bottom-Up:** We tested database migrations, data access, and business services together on a real temporary PostgreSQL database using test helpers to set up rooms and a simple fake notifier.
> - **Top-Down:** We tested the web API, bot commands, and Mini App screens in a real browser using stand-ins for external services and backend responses.
> - **OCR Evaluation:** We also ran a separate comparison harness across **71 labelled photos**—both synthetic and real—to evaluate accuracy and speed across OCR engines.

---

### Slide 14 — NFR Focus & Latency Benchmarks (`0:35`)
> Because of our risk-based strategy, three quality attributes got the most attention: **money accuracy and simultaneous approvals**, **security and room privacy**, and **reliability with accurate reminder timing**. High-volume load testing, long-term uptime, and slow-network testing were intentionally excluded for this pilot release.  
> Instead, we ran targeted **speed benchmarks**:
> - For text expenses, our built-in Vietnamese parser runs in under a millisecond, keeping a full end-to-end chat entry around **1.8 seconds** in fallback mode and **2.8 to 3.2 seconds** with Gemini.
> - For receipt photos, local OCR typically finishes in **1.6 to 2.9 seconds**, meeting our 3.5-second goal, whereas Gemini's free tier took **24 to 28 seconds**. That finding led us to process photos in the background with an automatic local fallback so Telegram never stalls.

---

### Slide 15 — System & Functional Execution (`0:30`)
> Moving to full system execution: we ran **111 automated end-to-end scenarios** against the real server, real database, and a real Chromium browser—with at least six scenarios for every implemented use case. **105 passed**, **6 stopped at known documented defects**, and **none failed unexpectedly**. That gives us **85 of 97 release features verified**, or **87.6 percent functional coverage**—and **83.5 percent** even if we exclude features with an open bug.  
> Alongside automation, we also ran **114 scripted functional cases** from our test workbook, with **74 passed and 40 failed**, building on our **34 live Telegram iOS cases** from the previous milestone. We keep a full breakdown of the 12 uncovered features ready in our Q&A notes.

---

### Slide 16 — Code Coverage, Defects & Acceptance Boundary (`0:40`)
> Finally, looking at code coverage across the whole backend with no modules excluded: our **unit suite reaches 91.6 percent statement coverage**, **96 percent of methods**, and **75.9 percent of branches**. On the **running server during system tests**, we hit **81.5 percent statement coverage**, **83.9 percent of methods**, **57.6 percent of branches**, and **85 percent of Mini App JavaScript functions** in Chromium—while release-only scenarios alone cover **70 percent** because deferred features still live in the codebase.  
> Instead of hiding bugs to show a perfect score, we kept all **6 known defect checks** active in our suite—three of which have already been patched in a follow-up update, leaving two open in-scope gaps and one deferred tie-break bug.  
> For acceptance testing, we verified real Telegram chats on iOS in the previous milestone, while this release ran against local stand-ins—so multi-device pilot testing, live cloud storage, and scanning real VietQR codes with banking apps remain our next milestone.
