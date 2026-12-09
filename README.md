# Kids Quiz House

A read-aloud learning quiz for ages 4 to 12: maths, spelling, science, geography, space, animals, chemistry, history, words and cartoon trivia. Each child creates a player with their name and age, questions start at their age level and adjust as they play, and the game picks up where they left off. Ira the unicorn gives hints, and stars buy things for a dream house. It runs entirely in the browser, with no login and no server. Progress is saved on the device it's played on.

## Put it online with GitHub Pages

1. On github.com, click **+** → **New repository**. Name it `kids-quiz`, choose **Public**, and click **Create repository**.
2. Click **uploading an existing file**, drag in everything: the `fonts` folder and the files `index.html`, `privacy.html`, `sw.js`, `telugu.js`, `questions.js`, `lessons.js`, `icon.png`, `icon-512.png`, `manifest.webmanifest`, `README.md`), and click **Commit changes**.
3. Go to **Settings** → **Pages**. Under "Build and deployment", set **Source** to **Deploy from a branch**, choose **main** and **/ (root)**, and click **Save**.
4. After a minute or two, it's live at `https://<your-username>.github.io/kids-quiz/`

## Put it on the iPad

1. Open the link in **Safari**.
2. Tap **Share** → **Add to Home Screen**. It opens full screen with its own icon.
3. The first time she taps the microphone in the Help screen, Safari asks for permission. Tap Allow.

## Adding questions

All the built-in questions live in `questions.js`. Open it on GitHub, click the pencil icon, copy a line in the right topic and change the words, then commit. Each line has:
- `age`: the youngest age band it suits (5, 7, 9 or 11)
- `d`: difficulty within that band (1 to 3)
- `q`, `a`, `w`: the question, the right answer, and three wrong answers
- `why`: the short tip shown after a wrong answer

Questions added in the Grown-ups tab are saved on that device only.

## Lessons

The Learn tab's lessons live in `lessons.js`. Each lesson has a title, an age range, and 3 or 4 short steps (a picture and a sentence) that Ira reads aloud, followed by 3 practice questions. To add a lesson, copy one in the same subject and change it.

## Privacy

Everything is saved on the device only. See `privacy.html`, which is linked from the game, for the full privacy and security note. Grown-ups can back up and restore progress from the Grown-ups tab.

## Offline

`sw.js` keeps a copy of the game on the device after the first visit, so it works without internet. If you add or rename files, add them to the list in `sw.js` and change `VERSION` (e.g. to `kqh-v2`).

## Telugu

Telugu words, numbers and letters live in `telugu.js`. Check them with a Telugu speaker and edit any line to match how your family says it. Turn Telugu on per child in Grown-ups → Topics, and record your own voice for each word under Grown-ups → Telugu.
