# Publication roadmap

**Set 2026-12-13.** The maintainer made the research autonomous: the agent owns finishing the study, the freeze,
the manuscript and the route to publication. Codex reviews the critical moments when it has quota. The plan below
follows Codex's review (`.state/codex/roadmap.out`, 2026-12-13). The agent checked every venue date against the
venue's own page on 2026-12-13.

## Decisions

| Question | Decision | Reason |
| --- | --- | --- |
| Another tuning round before the freeze (selective profiles, a regularised E2) | No | No E1 variant cleared the predeclared advancement rule in any stage ([E1 design](../../.state/analysis/gapdecomp/ceiling/E1-DESIGN.md), stopping rule). The 12–15% ceilings show what perfect hindsight could reach. Nothing yet shows that this is predictable. |
| Memory as a confirmatory primary | No: a separately registered follow-up study | It would add at least 1–2 weeks of development, audits and a storage rehearsal, plus a second confirmation commitment. d–h memory outcomes stay sealed until that study freezes. |
| Paper scope | CPU only | Matches the [CPU scope amendment](amendment-autopilot-primary.md). Title, abstract and scope change to match. |
| Framing | Lead with the saving of weekly Autopilot-style adaptation over carrying the initial request forward (a counterfactual baseline), paired with its harms, then the gain over weekly Autopilot-style | On the paired a/b exposures, weekly Autopilot-style reserved 25.3% and 39.8% less than carrying forward the initial request (descriptive), with shortfall frequency −16.30 pt on a and +2.55 pt on b ([development record](development-record.md#request-contrasts-for-the-locked-rule-2026-12-13), [harms](development-record.md#request-row-harms-2026-12-14)). The earlier "about 22% and 39.6%" were grid E rows, not the locked rule. The gain over Autopilot-style is small: +0.40% in b. It is reported at that scale. The 10% test against Autopilot-style stays primary. |
| The freeze | Run by the agent, after Codex's freeze review | Delegated by the maintainer on 2026-12-13 (see AGENTS.md). |

## Venues (checked 2026-12-13)

1. **arXiv preprint, cs.DC.** Posted by a human author from their own account. First-time submitters may need an
   endorsement ([arXiv endorsement](https://info.arxiv.org/help/endorsement.html)).
2. **ACM Middleware 2027, Experimentation and Deployment paper, Summer cycle**: abstract 2027-05-28, paper
   2027-06-04 (firm), notification 2027-09-13. The conference is in Kyoto, 2027-12-13 to 17, in person only.
   - Format: at most 12 pages, ACM sigconf at 9 pt, double-anonymous.
   - Preprints: arXiv is allowed, but the submission must use a different system name than any version posted
     online.
   - Disclosure: every use of generative AI must be disclosed. Substantive use needs a "Generative AI Usage"
     section after the bibliography.
   - Cost: an ACM open-access fee of $500 for members or $750 for non-members, unless the institution is in ACM
     Open.
   - Source: [call for papers](https://middleware-conf.github.io/2027/call-for-papers/). The Winter cycle (paper
     due 2026-12-04) has passed.
3. **ACM SoCC 2027, as the fallback if Middleware rejects.** No 2027 call yet. In 2026 it had a February and a
   July round. Plan from the real 2027 dates once they are posted ([SoCC](https://acmsocc.org/)).
4. **HotCloudPerf 2027 at ICPE, as a workshop option**: papers due 2027-02-01, 5 pages, single-anonymous,
   Gothenburg, 2027-05-24 or 25 ([HotCloudPerf](https://hotcloudperf.spec.org/)). It is only realistic if the
   confirmation finishes in January. Otherwise skip it, so the Middleware paper stays the full result.

## Milestones

| When | Milestone | Done when |
| --- | --- | --- |
| Dec 13–20 | Cell c transfer check | c's funnel, cohort review, usage download, audit and amended evaluation are complete. The result is in the [development record](development-record.md). |
| Dec 15–31 | d–h planning funnels (events only) | Five funnels are built one cell at a time within the disk limits, and each cohort review is approved. |
| Dec 20–31 | Restore cell a's usage; formal pilot | `audited("a")` passes, and the pilot and precision report are published. |
| In parallel, Dec | Reframe the story; draft the method and development figures | Title, abstract and scope are CPU-only. The intro leads with the saving against Request, then the gain over Autopilot-style. |
| Early Jan | **Freeze** | The checklist below is complete and Codex has reviewed it. |
| Jan – early Feb | Staged d–h confirmation | Each cell is run serially and its part sealed. Codex reviews the final results and a claim-to-source table. |
| Feb–Mar | Manuscript and artifact | The full draft and figures are done. The artifact reproduces from a fresh checkout. Codex reviews both together. |
| Apr | Human sign-off; arXiv | The human authors validate the claims and approve. The preprint is posted with the AI-use disclosure. |
| May | Submission-ready package | Anonymised, under a different system name, 12 pages, Middleware format. Abstract registered by 2027-05-28. |
| 2027-06-04 | Submit to Middleware (Summer cycle) | |
| Aug 18–22 | Rebuttal | |
| 2027-09-13 | Notification | If rejected: revise for SoCC 2027. |

## Freeze checklist (from Codex's review)

1. Record the maintainer's delegation and the approved amendment's digest.
2. Development evidence:
   - c's locked transfer evaluation is done;
   - the dated a–c development record is complete, including the failed E1 round;
   - the five d–h planning checks are done, using events only;
   - a's usage is restored and verified, and the formal pilot and precision report are published.
3. Commit the final method, comparator, evaluator, test order, development record and staged runbook. Give Codex
   a review packet containing:
   - the commit and the digest list;
   - the pilot binding, and the five planning bindings and inventories;
   - the storage and restore checks;
   - the one-campaign opening and retry rules.
4. Generate and verify the dated CPU freeze envelope (`cpu_protocol.freeze`). Commit the envelope and its digest
   on a **separate evidence branch**, and run the confirmation at the frozen code commit. The verifier compares
   the live `HEAD` to the recorded revision, so the envelope must not be committed on the execution branch. Codex
   checks the envelope, the evidence commit and the execution revision before d–h are opened.
5. Produce both sealed b/c fit parts and reduce the fit. Open the single campaign that binds all five d–h source
   inventories (`cpu_protocol.open_campaign`). Only then download d–h usage and score each cell in its staged run.

## Needs a human

- Author names, order and affiliations (the maintainer is sending them), and the submitting author.
- An arXiv account for that author, with a cs.DC endorsement if arXiv asks for one. Set this up early.
- Final validation of the claims, and approval to submit.
- The ACM open-access fee if the paper is accepted, and in-person attendance in Kyoto.
