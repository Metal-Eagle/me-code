# Changelog

## 0.12.0

- The app has a new name: **me-code**, powered by T3. For Home Assistant that is another app, so install it again. Turn off
  **T3 Code as a device** and **Let agents control my home** in the old app first, and then remove it.
- The integration is gone, with its device, its button and its action. The app doesn't need your configuration folder any
  more, and Home Assistant never has to restart for it. To start a task from an automation, use `conversation.process`.
- The entities and events are now called `me_code_…` instead of `t3_code_…`.
- The app's settings are under **me-code**, on top of the menu of T3 Code's settings. On a phone the button in the corner
  is gone, because it was in the way. On a bigger screen you can use both.

## 0.11.2

- The app's settings are no longer in T3 Code's settings menu. Open them with the button with the
  house in the corner of the page.
- The app has its own logo now, and is called **T3 Home Assistant App**, powered by T3. The integration has that name too.
  With **T3 Code as a device** on, restart Home Assistant once to see it. The device and its entities keep their names.

## 0.11.1

- **Don't speak when**: choose entities that keep it silent while one of them is on, true or home, such as a helper for
  when the baby sleeps. This goes before **Only speak when**. If you chose such a helper there, move it: there it lets
  the app speak.

## 0.11.0

- **Only speak when**: choose more than one entity, also switches, helpers and any on/off sensor. It speaks when one of
  them is on, true or home. What you chose before is kept.
- **Agents in this app**: buttons to install, update and remove Claude Code, Codex, Antigravity, GitHub Copilot, OpenCode,
  Kiro, Muse Code, Pi and fx. For threads that run in Home Assistant itself. Turn one on and sign in, in T3 Code's
  settings.
- T3 Code and its agents now run as a user without rights, and can't reach Home Assistant's configuration or token.
- A backup no longer restarts the app, and neither does a copy of the whole machine, as Proxmox makes. T3 Code stands still while its data is copied, and then goes on.
- The settings show when T3 Code was last updated, and when the app last looked for a new version. **Update now** is only
  there when there is a new version, else it is **Check for updates**.
- With **Update by itself** off, the app still looks for new versions. Before, it only looked once after it started.
- A problem that is over no longer stays on the settings page.
- Voice tasks get a clearer title, without "Okay, can you" and "uh".
- A saved setting that can't be used no longer resets all the others.
- Much less in the logs of the app and of Home Assistant's Supervisor.

## 0.10.1

- The app and the integration now have **(Unofficial)** in their name. With **T3 Code as a device** on, restart Home
  Assistant once to see it. The device and its entities keep their names.

## 0.10.0

- The app only takes a new T3 Code after its page was tested in this app, so an update that breaks the page is held back.
  When there are no test results for three days, it takes the newest version as before.
- Installing and updating the app is faster: Home Assistant downloads it instead of building it.

## 0.9.2

- After choosing another channel under **Releases**, the app looks for its version at once. Before, that could take up to
  12 hours, or a press on **Update now**.
- The settings page says it when the app does not answer. When the menus could not be filled, it tries again.

## 0.9.1

- The integration is now called **T3 Code**, without "(unofficial)". That word is only in the readme now. With **T3 Code
  as a device** on, restart Home Assistant once to see the new name.
- New banner: light, with a blue house.

## 0.9.0

- Faster: the settings open in about half the time, and T3 Code's page opens sooner in a browser that has not seen that
  version yet.
- By voice you hear what the agent is going to do as soon as it says so. Before, that always took four seconds. With a
  longer **Reply within** it still waits for the answer first.
- After a restart or a backup, the page shows T3 Code within a second or so of it running, instead of up to five.
- The settings say at the top that they are from this app, with its version.

## 0.8.1

- The app stops in time for a backup again. With **T3 Code as a device** on, it waited too long for Home Assistant's own
  connection. Home Assistant then killed it, showed an error and did not start it again.

## 0.8.0

- **T3 Code as a device**: turn it on, and the app puts the T3 Code integration in Home Assistant. After one restart it
  is discovered by itself. You get the entities on a device, a button that stops the last task, and the action
  `t3_code.start_task`. It also brings the icon of a T3 house for the sidebar.
- For this the app can now write in Home Assistant's configuration folder. It only touches `custom_components/t3_code`,
  and only when you turn this on or off.
- **Tell me in the morning** is gone.

## 0.7.1

- Menus on the settings page look like those of T3 Code, and long ones can be searched.
- **Projects** and **Also send to** are menus in which you can choose more than one.

## 0.7.0

- Answer agents' questions on your phone: the notification has the options as buttons, and one to type an answer. It
  goes away when the question is answered somewhere else.
- **Send them to my phone** also works without asking aloud. It is on, for the projects you chose under
  **Questions from agents**.
- "What did I miss?" tells what is done, what failed and what waits for you. If you want, once by itself in the morning.
- **Show it in Home Assistant**: entities and events about what your agents do, for dashboards and automations. Off until
  you turn it on.
- **Let agents control my home**: only what you expose to voice assistants. Off until you turn it on.

## 0.6.0

- Questions from your own threads can be asked aloud, and your answer goes to T3 Code. Off until you turn it on under
  **Questions by voice** and choose the projects and the satellite.
- It first asks if it may ask. After "no" or no answer it asks again in 15 minutes, or the time you choose. This is also
  how questions about voice tasks are asked now, unless you are still in the conversation about that task.
- "Ask me in an hour" sets another time, and "I'll do it on screen" stops it for that question.
- An answer that is none of the options is said back first. "Tea" is enough for "Tea (Recommended)".

## 0.5.0

- You hear something within about five seconds: the answer, or else the agent's own short "I'm going to do that". It then
  goes on with the task and tells you how it went.
- **Reply within** replaces **Wait for an answer**, and starts at 5 seconds. A wait you chose before is not kept.
- New logo: T3 in a house.

## 0.4.0

- The app's settings are now in T3 Code's own settings, under **Home Assistant**, and look the same. The bar on top is gone.
- **Default project** for voice is near the top. Every choice is saved at once.

## 0.3.0

- Connect your machine once, on the **Voice** tab: its projects and threads then show in T3 Code here, in every browser
  and phone, also over https and from outside. One pairing code does this and the link for voice.

## 0.2.0

- T3 Code's own web interface, in Home Assistant's sidebar. You are signed in by itself.
- Link your machine in T3 Code's own settings. Voice uses it by itself, or lets you choose when there are more.
- The app no longer removes other links when you link a machine.

## 0.1.0

First version.

- Runs the official T3 Code release, stable or nightly, and links it to your own machine.
- A voice assistant for Home Assistant: short answers at once, long tasks in the background.
- Questions and results are spoken where you asked, or sent as a notification.
