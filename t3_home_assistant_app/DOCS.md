# T3 Home Assistant App

**Unofficial. Not made by, or affiliated with, T3 Tools, Inc.**

Say something to a voice satellite, and an agent on your own T3 Code machine does it.
A short question is answered at once. For a long task you hear "I'm on it", and later how it went.

## Read this first

- **Tasks run on your T3 Code machine, with the rights T3 Code has there.** If it runs as root, so do the tasks.
- **Anyone a voice satellite can hear can give a task.** That includes visitors and the TV.
- The app starts with *Auto*: the agent asks before risky actions, and you approve those in T3 Code, never by voice.
  *Full access* never asks. Choose it only if you accept what the two points above then mean.
- What you say goes to the AI provider you use in T3 Code.

## What you need

- A machine with T3 Code (0.1.17 or newer) and a signed-in agent, that Home Assistant can reach on your network.
- About 400 MB of free memory and 2 GB of disk on the Home Assistant machine.
- A 64-bit Intel/AMD or ARM processor.

## Set up

1. Start the app and open its page, **T3 tasks** in the sidebar. The first start downloads T3 Code.
2. Run `t3 pair` on your T3 Code machine. Paste the link it shows on the page, or fill in the address and the code.
   Use the address Home Assistant can reach, not `localhost`. The code works once and is not kept.
3. Try a sentence on the page.
4. Go to **Settings > Devices & services**. Add the *Wyoming Protocol* integration Home Assistant found: "T3 Home Assistant App".
5. Go to **Settings > Voice assistants**, add an assistant and choose "T3 Home Assistant App" as its conversation agent.
   Turn off *Prefer handling commands locally* if everything has to go to T3 Code.
6. Give the assistant its own wake word in the settings of your voice satellite, if it can have a second one.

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

## News about tasks

A result is spoken on the satellite you asked, unless it is quiet time or nobody is home (if you set that).
It is also sent to the notifications you chose. With none chosen, it shows in Home Assistant itself.

## Stable or nightly

Choose it on the app's page. The app takes a new version when no task is running, and goes back to the old one when the
new one does not start. T3 Code can't open data from a newer version, so after changing from nightly to stable the app
stays on its version until stable catches up.

## Let tasks use Home Assistant

The app does not give your T3 Code machine access to Home Assistant. If you want tasks to control your home, add Home
Assistant's MCP server to T3 Code on that machine yourself.

## Remove the link

Choose **Remove link** on the page. That ends it on both sides. From your machine,
you can end it under T3 Code's sharing and access settings: the entry is called "T3 Code" with the app's host name.
A link also ends after 30 days without use; the app uses it every day.

Home Assistant's backups contain the link. Keep them as safe as a password.

## Problems

- **"I can't reach your T3 Code machine":** is it on, and does its address work from Home Assistant?
  T3 Code must listen on your network, not only on `localhost`.
- **Every answer is "I'm on it":** choose a faster model, or a longer wait, on the page.
- **No spoken news:** the satellite must support announcements. Otherwise choose a speaker and a voice on the page.
