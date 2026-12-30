# T3 Home Assistant App

Powered by T3. An unofficial project, not made by T3 Tools, Inc.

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
   When it asks to set up agents, choose **Start without an agent**: yours are on your own machine.
2. Run `t3 pair` on your T3 Code machine. Open the settings of the app, with the button with the house in the corner, and paste
   the link it shows, or fill in the address and the code. Use an address Home Assistant can reach, not `localhost`.
   You do this once, for all your browsers and phones.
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
| "What did I miss?" | Tells what is done, what failed and what waits for you |

The app understands these fixed sentences in English and Dutch. Other requests can be in any language your agent speaks.

## Questions by voice

When an agent has a question, the app asks it aloud and sends your answer to T3 Code. It always does this for tasks you
gave by voice. For your own threads, turn on **Ask questions from my threads** in the app's settings, and
choose a satellite and the projects. Your machine must be connected with **Show projects and threads** on.

It first asks if now is a good time:

| Say | What happens |
| --- | --- |
| "Yes" | You hear the question and its options |
| "No", something unclear, or nothing | It asks again in 15 minutes, or the time you chose |
| "Ask me in an hour" | It asks again then |
| "I'll do it on screen" | It does not ask this question again |

Answer with an option, "the second one", or your own words, which are said back to you first. If you answer in T3 Code,
the app stops asking. You get one notification for each question. In quiet time, or while something at
**Don't speak when** is on, nothing is asked aloud.

- **Anyone the satellite can hear can answer**, also for threads with more access than voice tasks have. So choose only
  projects where you accept that. Approvals are never given by voice.
- T3 Code lets a link answer only the threads it started. For your own threads the app uses the sign-in that also shows
  them, with full access. It only uses it to find questions and to answer them.
- Agents ask better questions with the **Instruction for your agents** from that page in their CLAUDE.md or AGENTS.md.

### On your phone

Choose your phone at **Also send to** (it is there when it has the Home Assistant app). A question then comes with its
options as buttons, and **Answer** to type your own. Android shows three buttons: with four options, type the other ones.
The notification goes away when the question is answered somewhere else.

With **Ask questions from my threads aloud** off and **Send them to my phone** on, questions only go to your phone.
Whoever holds the phone can answer. Approvals are still given in T3 Code only.

## What did I miss?

It tells about the time since you last asked, or the last day the first time. Ask again within five minutes to hear the
same. What you settled in T3 Code is left out. With **"What did I miss?" about all my threads** off, it only knows the
tasks you gave by voice.

## T3 Code in Home Assistant

1. Turn on **T3 Code as a device** in the app's settings. The app copies its integration to
   `custom_components/t3_code`.
2. Choose **Restart…** there. Home Assistant only finds new integrations when it starts.
3. Open **Settings > Devices & services** in Home Assistant. T3 Home Assistant App is there as discovered: choose **Add**.

You get a device with the entities below, a button **Stop the last task**, and the action `t3_code.start_task`. The
sidebar gets the icon of the app, a house, unless you chose another; you can use `t3:house` on dashboards too. When an update of
the app brings a new integration, **Restart…** shows again.

Turn it off to remove the device and the files again. Do that before you remove the app.

- The app needs to write in Home Assistant's configuration folder for this. It only touches `custom_components/t3_code`,
  and nothing when this is off.
- Everyone who uses this Home Assistant can see the titles of your threads and start or stop tasks, not only
  administrators.
- Entities are unavailable when the app is away for more than 90 seconds.

**Entities without a device** gives the same four entities without the integration. They can't be renamed.

| Entity | State |
| --- | --- |
| `sensor.t3_code_running` | How many threads are running, with their titles in `threads` |
| `sensor.t3_code_waiting` | How many wait for you, with their titles in `threads` |
| `binary_sensor.t3_code_needs_you` | On when one waits for you |
| `sensor.t3_code_last_result` | `completed`, `failed`, `interrupted` or `cancelled`, with `title`, `text` and `ended` |

| Event | Data |
| --- | --- |
| `t3_code_finished` | `title`, `status`, `text`, `thread_id` |
| `t3_code_needs_you` | `title`, `thread_id` |

```yaml
triggers:
  - trigger: event
    event_type: t3_code_finished
    event_data:
      status: failed
```

They are about all your threads when your machine is connected with **Show projects and threads** on, else about voice
tasks. They are looked at every 15 seconds.

```yaml
actions:
  - action: t3_code.start_task
    data:
      text: In garden app, look why the last build failed
```

The action gives back what the app would say. Without the device, use `conversation.process` with this app's agent.

## News about tasks

A result is spoken on the satellite you asked, unless it is quiet time. With entities chosen at **Only speak when**, one of
them must also be on, true or home, such as a person or a helper you switch yourself.
While one of the entities at **Don't speak when** is on, true or home, nothing is spoken, whatever else you chose. Use it
for a helper such as "Baby sleeps". It also stays silent when Home Assistant doesn't know the state of one of them.
It is also sent to the notifications you chose. With none chosen, it shows in Home Assistant itself.

## Agents in this app

Your agents normally work on your own machine. To run threads in Home Assistant itself too, install an agent under
**Agents in this app** in the app's settings. Then turn it on and sign in, in T3 Code under **Settings > Providers**.
When it is not listed there, choose **Add provider**.
Voice tasks still go to your own machine.

- It uses the memory and disk of your Home Assistant machine: up to 1 GB of disk for one agent.
- Each comes from its maker's own installer. **Update** gets the newest version, and they stay when this app is updated.
- They run as a user without rights in this app. They can reach your network and the internet, but not Home Assistant's
  configuration or token.
- Backups have their sign-ins but not the programs. After restoring one, install them again.

## Stable or nightly

Choose it in the app's settings. The app takes a new version when it was tested in this app and no task is running, and goes back to the old one when the
new one does not start. When there are no test results for three days, it takes the newest version. T3 Code can't open data from a newer version, so after changing from nightly to stable the app
stays on its version until stable catches up.

The settings show the version, when it was last updated and when the app last looked. **Update now** is there when there is
a new version, else **Check for updates**.

## Let tasks use Home Assistant

Turn on **Let agents control my home**. The app then adds itself to T3 Code on your machine, as the MCP server
`t3-home-assistant-app`. Threads you start after that can find entities, read them and run actions on them. Your machine
must be connected with **Show projects and threads** on.

- **It is for every agent on that machine**, not only for voice tasks.
- Agents see and use **only what you expose** to voice assistants, under **Settings > Voice assistants > Expose**. Look at
  that list first: it can have locks, garage doors, or scripts that do more.
- Whether an agent asks you before it does something depends on the access its thread has in T3 Code.
- An agent can be misled by what it reads, such as a web page. Don't expose what must never go wrong.
- Your machine reaches the app at port 10401 of Home Assistant, over plain http on your own network. Don't open that port
  to the internet. The app uses its own key for this, not a Home Assistant token. The key is in T3 Code's settings on your
  machine, and ends when you turn this off.

## Remove the link

Choose **Remove** in the app's settings. That ends the link on both sides. The sign-in that shows projects and threads you
end on your machine: remove "T3 Home Assistant App" under T3 Code's sharing and access settings. From your machine,
you can end it under T3 Code's sharing and access settings: the entry is called "T3 Code" with the app's host name.
A link also ends after 30 days without use; the app uses it every day.

During a backup T3 Code stands still, so its page can wait for a moment.

Home Assistant's backups contain the link and the sign-in. Keep them as safe as a password.

## Problems

- **No Home Assistant in T3 Code's settings:** a new T3 Code can have another menu. The app then shows a bar on top with
  **App settings**, a few seconds after you open T3 Code's settings.
- **"I can't reach your T3 Code machine":** is it on, and does its address work from Home Assistant?
  T3 Code must listen on your network, not only on `localhost`.
- **Every answer is "I'm on it":** the agent has not said anything yet by then. Choose a faster model, or a higher
  **Reply within**, on the page.
- **No spoken news:** the satellite must support announcements. Otherwise choose a speaker and a voice on the page.
