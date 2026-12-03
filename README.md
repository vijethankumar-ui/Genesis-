# GENESIS

**Researchers can ask. Your genome stays home.**

GENESIS lets researchers ask one question about a person's genome without ever seeing the genome. People decide what their genome is used for, and they can see every question.

- **Participants** say yes or no to each kind of research, choose an end date, and see who asked about them.
- **Researchers** propose a project. Once an admin approves it, they can ask about one person ("does P-0042 carry this version?") or about the whole group ("how many people carry it?").
- **Admins** approve researchers and projects, hand out joining codes and check the audit log. They can't ask questions or read answers.

## Set it up

You need Python 3.11 or newer, PostgreSQL 15 or newer, and about 500 MB of space.

1. Start PostgreSQL. With Docker, choose a password and run:

   ```powershell
   docker run -d --name genesis-pg -e POSTGRES_PASSWORD=choose-a-password -p 127.0.0.1:5432:5432 postgres:16
   ```

2. Install what GENESIS needs, then make your settings file:

   ```powershell
   pip install -r requirements.txt
   ```
   ```powershell
   Copy-Item .env.example .env
   ```

   Put your database password in `.env`. If this folder syncs to OneDrive, Dropbox or similar, also set `GENESIS_DATA_DIR` to a folder that doesn't.

3. Create the keys, the database and the first accounts, and load the genomes. This downloads 214 MB and takes a few minutes:

   ```powershell
   python -m app.setup --examples
   ```

   `--examples` adds a researcher with an approved project and a participant, so there's something to try. The passwords are in `sign-in.txt` in your data folder. Change them in the app, then delete that file.

4. Start GENESIS and open http://localhost:8200:

   ```powershell
   python -m app
   ```

## The data

The genomes are real: 2,504 people and 4,932 spots on chromosome 22, from the [1000 Genomes Project](https://www.internationalgenome.org/) (phase 3). Those volunteers agreed that anyone may use their data, and their names aren't known.

**The permissions are made up.** Those volunteers never used this app, so setup gives 2,400 of them random yes and no choices. The other 104 places are for people who join through the app. Say this in anything you present or publish.

The whole of chromosome 22 has about 1.1 million spots and would need some 60 GB once encrypted, so GENESIS loads the 8 best-known ones and common ones spread evenly along the rest.

## What happens to a question

| Check | What it asks |
|---|---|
| Sign-in | Is it really them? The browser signs every request with a key that can't be copied out of it, and each signature works once. |
| Project | Are they on an approved project, and is this its purpose? |
| Permission | Has this person said yes to this purpose, and is that still true right now? |
| Vault | Is the stored record exactly as it was written? Records are encrypted (AES-256-GCM) and signed (Ed25519). |
| Limit | Are there questions left? A team has 10 for each person. All projects together have 30 for each person and purpose, for good. |
| Answer | One answer goes back: yes, no or unknown, or a blurred and rounded count. Counts below 5 are hidden. |

Every decision goes into an audit log that can only be added to. Each entry is tied to the one before it, so a change shows.

## Is it secure?

The first version let 6 of 15 attacks through. This one blocks all 15, and 15 more. See [the results](security_testing/reports/RESULTS.md), or run them yourself ([how](security_testing/README.md)).

**It isn't ready for real patients.** Before that it would need:

- an ethics review, and legal advice on genetic data where you are
- hosting with HTTPS, backups, monitoring, and the keys kept in a proper key service
- a real way to check who people are, email confirmation and two-step sign-in
- limits on how often someone can try to join
- an outside security test

It runs as one process on one computer. For use beyond that computer, put it behind HTTPS and set `GENESIS_HOSTS` to the name people will use.

## Tests

PostgreSQL has to be running. The tests make their own database (`genesis_test`) and a temporary folder, so they never touch your data.

```powershell
python -m pytest
```

## Where things are

```
app/
  api/            the web addresses: accounts, permissions, projects, questions, admin
  core/           settings and limits (config.py), sign-in (security.py)
  services/       the rules: consent, questions, audit log, loading the data
  db/             the database tables
  static/         the pages
  setup.py        python -m app.setup
genesis_plugin/   the encrypted vault
privacy/          question limits and the queries themselves
security_testing/ the attacks and their results
tests/            tests for the app
```

The font is [Nunito](https://github.com/googlefonts/nunito), under the SIL Open Font License.
