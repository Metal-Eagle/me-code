# T3 Home Assistant App

**Unofficial. Not made by, or affiliated with, T3 Tools, Inc.**

T3 Code's own web interface in Home Assistant's sidebar, and tasks by voice.

Say something to a voice satellite, and an agent on your own T3 Code machine does it.
A short question is answered at once. For a longer task you hear within about five seconds what the agent is going to
do, or else "I'm on it", and later how it went.

## Read this first

- **Tasks run on your T3 Code machine, with the rights T3 Code has there.** If it runs as root, so do the tasks.
- **Anyone a voice satellite can hear can give a task.** That includes visitors and the TV.
- The app starts with *Auto*: the agent asks before risky actions, and you approve those in T3 Code, never by voice.
  *Full access* never asks. Choose it only if you accept what the two points above then mean.
- **Every Home Assistant administrator can use T3 Code here**, with all it is linked to. There is no second sign-in.
- What you say goes to the AI provider you use in T3 Code.

## What you need

- A machine with T3 Code (0.1.17 or newer) and a signed-in agent, that Home Assistant can reach on your network.
- About 400 MB of free memory and 2 GB of disk on the Home Assistant machine.
- A 64-bit Intel/AMD or ARM processor.

## Set up

1. Start the app and open its page, **T3 Code** in the sidebar. The first start downloads T3 Code.
2. Run `t3 pair` on your T3 Code machine. In the app, open **Settings > Home Assistant** and paste the link it shows, or fill in the address and the
   code. Use an address Home Assistant can reach, not `localhost`. You do this once, for all your browsers and phones.
3. Choose a **Default project** there: that is where a task you give by voice starts. Then try a sentence.
4. Go to **Settings > Devices & services**. Add the *Wyoming Protocol* integration Home Assistant found: "T3 Home Assistant App".
5. Go to **Settings > Voice assistants**, add an assistant and choose "T3 Home Assistant App" as its conversation agent.
   Turn off *Prefer handling commands locally* if everything has to go to T3 Code.
6. Give the assistant its own wake word in the settings of your voice satellite, if it can have a second one.

## Your machine's projects and threads

With **Show projects and threads** on, the app stays signed in to your machine and passes everything on. Your browser
only talks to Home Assistant and never gets the sign-in. The app takes a new sign-in every week. When it was off for more
than 30 days, connect again.

This sign-in can do everything T3 Code can do on that machine, so every Home Assistant administrator can too. Turn it off
if you only want voice: a link for voice can do no more than the access you choose.

T3 Code's own **Add environment** also works, but only for the browser you do it in.

## What you can say

| Say | What happens |
| --- | --- |
| Anything | Starts a task, in the project you chose or in an empty folder |
| "In garden app, fix the clock" | Starts it in that project |
| Something more in the same conversation | Goes on with the same task |
| "Continue with the last task and add a test" | Goes on with the last one |
| "What are you doing?" | Names the running tasks |
| "Stop" | Stops this task, or else the last one |

The app understands these fixed sentences in English and Dutch. Other requests can be in any language your agent speaks.

## Questions by voice

When an agent has a question, the app asks it aloud and sends your answer to T3 Code. It always does this for tasks you
gave by voice. For your own threads, turn on **Ask questions from my threads** under **Settings > Home Assistant**, and
choose a satellite and the projects. Your machine must be connected with **Show projects and threads** on.

It first asks if now is a good time:

| Say | What happens |
| --- | --- |
| "Yes" | You hear the question and its options |
| "No", something unclear, or nothing | It asks again in 15 minutes, or the time you chose |
| "Ask me in an hour" | It asks again then |
| "I'll do it on screen" | It does not ask this question again |

Answer with an option, "the second one", or your own words, which are said back to you first. If you answer in T3 Code,
the app stops asking. You get one notification for each question. In quiet time nothing is asked aloud.

- **Anyone the satellite can hear can answer**, also for threads with more access than voice tasks have. So choose only
  projects where you accept that. Approvals are never given by voice.
- T3 Code lets a link answer only the threads it started. For your own threads the app uses the sign-in that also shows
  them, with full access. It only uses it to find questions and to answer them.
- Agents ask better questions with the **Instruction for your agents** from that page in their CLAUDE.md or AGENTS.md.

## News about tasks

A result is spoken on the satellite you asked, unless it is quiet time or nobody is home (if you set that).
It is also sent to the notifications you chose. With none chosen, it shows in Home Assistant itself.

## Stable or nightly

Choose it under **Settings > Home Assistant**. The app takes a new version when no task is running, and goes back to the old one when the
new one does not start. T3 Code can't open data from a newer version, so after changing from nightly to stable the app
stays on its version until stable catches up.

## Let tasks use Home Assistant

The app does not give your T3 Code machine access to Home Assistant. If you want tasks to control your home, add Home
Assistant's MCP server to T3 Code on that machine yourself.

## Remove the link

Choose **Remove** under **Settings > Home Assistant**. That ends the link on both sides. The sign-in that shows projects and threads you
end on your machine: remove "T3 Home Assistant App" under T3 Code's sharing and access settings. From your machine,
you can end it under T3 Code's sharing and access settings: the entry is called "T3 Code" with the app's host name.
A link also ends after 30 days without use; the app uses it every day.

Home Assistant's backups contain the link and the sign-in. Keep them as safe as a password.

## Problems

- **No Home Assistant in T3 Code's settings:** a new T3 Code can have another menu. The app then shows a bar on top with
  **App settings**, a few seconds after you open T3 Code's settings.
- **"I can't reach your T3 Code machine":** is it on, and does its address work from Home Assistant?
  T3 Code must listen on your network, not only on `localhost`.
- **Every answer is "I'm on it":** the agent has not said anything yet by then. Choose a faster model, or a higher
  **Reply within**, on the page.
- **No spoken news:** the satellite must support announcements. Otherwise choose a speaker and a voice on the page.
