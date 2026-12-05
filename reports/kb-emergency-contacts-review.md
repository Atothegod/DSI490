# KB 1669 / 1784 for approval (revised 2026-12-05)

**Status: awaiting the owner's review.** Both documents are `mock_unreviewed`. Claude does not change that.

Per the owner's instruction "KB ใช้เฉพาะข้อมูลที่ยืนยันจากเว็บไซต์ทางการได้", both documents were cut down. They now hold only facts stated on the agencies' own websites. The last sentence of each is about the bot itself, not about the agency.

Production refuses to start until both are approved: `status=approved`, with `reviewed_by` and `reviewed_at` filled in.

## What the user sees

The bot shows these contact lines at consent (before and on decline), for a critical case, and during a Gemini outage:

- • สายด่วน 1669 แจ้งเหตุเจ็บป่วยฉุกเฉิน (สพฉ.) — 1669
- • สายด่วน 1784 กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) — 1784

## 1669: `emergency_1669_how_to_call`

| Field | Value |
|---|---|
| title | สายด่วน 1669 แจ้งเหตุเจ็บป่วยฉุกเฉิน (สพฉ.) |
| text | เจ็บป่วยฉุกเฉิน โทร 1669 ซึ่งเป็นหมายเลขของสถาบันการแพทย์ฉุกเฉินแห่งชาติ (สพฉ.) บอทไม่สามารถโทรแจ้งแทนได้ ผู้แจ้งต้องโทรเอง |
| hotline | 1669 |
| source_org | สถาบันการแพทย์ฉุกเฉินแห่งชาติ (สพฉ.) |
| Source URL | https://www.niems.go.th/ |
| Checked | 2026-12-05 |
| status | mock_unreviewed |

| Claim | Where it is on the official site |
|---|---|
| 1669 is the number for emergency illness | Home page header: "เจ็บป่วยฉุกเฉิน โทร.1669" |
| It belongs to สพฉ. | The site itself (niems.go.th) |

**Removed** because the official page does not state them:

- 24 hours
- free
- the 9 steps before calling
- that the operator asks about symptoms

The old source was a Bangkok Hospital Hua Hin page. The สพฉ. news pages that might say more returned 404.

## 1784: `emergency_1784_flood_report`

| Field | Value |
|---|---|
| title | สายด่วน 1784 กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) |
| text | สายด่วน 1784 ของกรมป้องกันและบรรเทาสาธารณภัย (ปภ.) แจ้งเหตุได้ 24 ชั่วโมง บอทไม่สามารถโทรแจ้งแทนได้ ผู้แจ้งต้องโทรเอง |
| hotline | 1784 (was `1784;1669`) |
| source_org | กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) |
| Source URL | https://www.disaster.go.th/contact/central |
| Also confirms | https://dpmreporter.disaster.go.th/portal/contact-us/hotline |
| Checked | 2026-12-05 |
| status | mock_unreviewed |

| Claim | Where it is on the official site |
|---|---|
| 1784 belongs to ปภ. | contact/central heading "1784 : กรมป้องกันและบรรเทาสาธารณภัย"; the dpmreporter page lists 1784 under "สายด่วน" |
| Reports accepted 24 hours | contact/central: "แจ้งเหตุได้ 24 ชม." |

**Removed** because the official pages do not state them:

- the name "สายด่วนนิรภัย"
- the list of incidents to report
- the 5 items to prepare
- LINE @1784DDPM
- อบต./เทศบาล as another channel
- the 1669 reference

The old source was a Post Today article.

## Other KB documents

Other documents still mention these numbers with news sources, for example `emergency_hotline_overview` and `safety_prepare_before_flood`. They are not contact cards, and like every unapproved document they are not used in production. They should get the same official-source pass before anyone approves them.

## To approve (done by the owner or a designated reviewer, not by Claude)

Set these on both rows in `dspy-agent/app/knowledge_th.csv`:

- `status=approved`
- `reviewed_by=<name>`
- `reviewed_at=<YYYY-MM-DD>`

`missing_emergency_contacts()` then returns `[]`, and production can start.
