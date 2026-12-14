# Efantas Terms of Use

[English](TERMS.md) | [한국어](TERMS.ko.md) | [日本語](TERMS.ja.md)

<!-- efantas-terms-version: v0.4 -->

**Terms version: v0.4.** This is the approved English translation. The [Korean text](TERMS.ko.md) is the reference under Article 14; it prevails if the texts differ. The Japanese document is a reading guide, not an approved full translation.

> This is a reading document. The checkboxes and input fields quoted in Appendix A describe the app's consent screen. Editing or checking a Markdown file does not register consent or enable a feature.

[App consent](#how-consent-is-recorded) · [Full terms](#article-1-purpose) · [Korean server reference](#server-consent-reference) · [Responsible use](RESPONSIBLE_USE.md)

## How consent is recorded

1. The app retrieves the current wording and Terms version from `GET /api/v1/identity/terms`.
2. The user reviews that wording in the app and selects the actual consent control. Where required, enter the confirmation phrase displayed on the screen.
3. The server validates the consent values and version before enabling the feature. If the server supplies `typed_confirms`, the Korean screen displays `동의합니다` and the English screen displays `I agree`. Only leading/trailing whitespace is ignored; comparison is case-sensitive. With an older server, follow its actual supplied phrase.
4. The server records the time and Terms version in the audit log. A version change pauses the affected feature until renewed consent. Stored settings and data remain, retention periods continue, and settings that disabled face blurring apply blurring again.

The approved full text follows. Approval here records the project owner's decision, not review by legal counsel. Article 14 specifies the reference language.

---

Effective date: 2026-11-28

## Article 1 (Purpose)

These Terms set out what a person who installs, runs or uses the Efantas software (the "Software") (the "User", addressed in these Terms as "you") must observe, and the scope of responsibility.

## Article 2 (Relationship to the License)

1. The source code of the Software is distributed under the Apache License 2.0. These Terms do not restrict or change the rights granted by the Apache License 2.0.
2. These Terms describe the legal and ethical responsibilities you bear when using the features of the Software, and the consent procedure for turning on risk features.
3. Third-party models, data and services that the Software loads or calls are subject to their own licenses and terms (Article 9).

## Article 3 (Definitions)

1. **Input Material**: the photos, video, streams and screen captures that you put into the Software.
2. **Real-Person Identification Feature**: the feature that finds a specific real person, or determines whether someone is the same person, by physical characteristics such as the face.
3. **Internet Auto-Collection Feature**: the feature that uses a search term you enter to find photos of a person on a search service and brings them in as reference candidates for real-person identification.
4. **External Service**: a service outside the Software, such as an LLM API, an image search API or a model repository (Hugging Face, Roboflow, Kaggle and the like).
5. **Developer**: the copyright holder(s) of the Software and its contributors.
6. **Analysis Server**: the server of the Software that you choose in the app, which runs the analyses and keeps their data and records. It may be the computer on which you use the app, or another device you have connected.

## Article 4 (Nature of the Software and Disclaimer of Warranty)

1. The Software runs on the devices on which you installed it (the computer on which you use the app, and the Analysis Server). The Developer does not access your Input Material, results or settings, and the Software does not send usage information to the Developer.
2. The Software is provided "as is". Detection, reading, identification and determination results can be wrong (false positives, false negatives, misidentification), and the Developer does not warrant accuracy, completeness or fitness for a particular purpose.
3. You are responsible for judgments and actions based on the results (such as reporting, disciplinary action, access control or disclosure). A decision that affects a person's rights or interests must not be made on the results alone; it must be made only after a human has checked directly.

## Article 5 (Your Responsibilities)

1. You must have obtained the Input Material lawfully and must have the right to use it.
2. Where a person appears in the Input Material, you must comply with the laws and regulations on portrait rights, personal information and biometric information. Examples: the Personal Information Protection Act of the Republic of Korea; the EU General Data Protection Regulation (GDPR) and Artificial Intelligence Act (AI Act); the Illinois Biometric Information Privacy Act (BIPA) of the United States. The law of the place where you are and the law of the place where the person recorded is may both apply.
3. You must comply with the terms of External Services. Example: the clauses of social media platforms that prohibit automated collection.
4. You are yourself responsible for legal disputes and damage arising from your use of the Software.
5. **If you use the Software for a crime or an unlawful act, all resulting civil, criminal and administrative liability lies with you, the person who committed the act.** The Developer does not know and cannot control what you do with the Software.
6. If a third party brings a claim, lawsuit or objection against the Developer because of your use, you shall resolve it at your own expense and compensate the Developer for the damage the Developer has suffered.

## Article 5-2 (Copyright and Trademarks)

1. Where the Input Material, or a reference image that you provide (such as an image showing what to look for), is another person's work (such as video, a photo, a drawing or a character), you must have the rights or the legal basis needed to put it into the Software, analyze it and keep the results. The extent to which copying for analysis is permitted differs from country to country, and the Developer does not warrant that your use is lawful.
2. The results that the Software produces (such as evidence images, object crops, and files that you save or export) contain parts of the Input Material as they are. The rights in those parts remain with their original holders, and the Developer grants you no right in the results. You are responsible for sharing, posting or distributing the results.
3. A result in which the Software finds a character or a logo means only that the images look alike. It does not indicate a relationship with the rights holder, the rights holder's permission, or whether an item is genuine.
4. When you use a function that sends material to an External Service (such as the external LLM quick answer, confirmation with an external vision model, improvement of unknown results, or an external LLM tool (MCP) that you connect), parts of the Input Material or of the results are transmitted to that service. How that service handles what it receives (including whether it uses it for training) is governed by that service's terms, and checking those terms is your responsibility (Article 5(3) and Article 9(3)).
5. Copyright and portrait rights must each be respected separately. Even if you hold the copyright in the Input Material or have permission to use it, your obligations toward the people who appear in it (Article 5(2)) remain. Permission under copyright does not replace the obligations concerning portrait rights, personal information and biometric information, and the consent of a person who was filmed does not resolve copyright issues either.

## Article 6 (Prohibited Conduct)

You must not use the Software to do any of the following.

1. Tracking or surveilling a specific individual without that individual's consent or a legal basis; or using the Software to prepare or commit a crime such as stalking, harassment, intimidation or a sexual offense.
2. Using an identification result to disclose a specific person's personal details (such as name, address or contact information) or to defame that person.
3. Inferring sensitive characteristics, such as race or ethnicity, political or religious views, health or sexual orientation, from a face or appearance; or classifying or discriminating against people on the basis of such an inference.
4. Identifying a minor without the consent of the minor's legal representative.
5. Processing illegally filmed material, or video that was filmed or distributed without consent; or identifying a person who appears in such material or video.
6. Carrying out real-time remote biometric identification in a public place, where laws or regulations prohibit it or require authorization, without meeting those requirements.
7. Collecting photos or video in a manner that violates the terms of an External Service.
8. Indiscriminately gathering face photos of multiple people to build up face data (scraping faces in bulk from the internet or from CCTV footage to create data for identification is prohibited in a number of countries).
9. Attempting to find out who a person you do not know is from that person's face (the Software does not provide a function that searches the internet by face).
10. Use that violates the license of a model or of data (for example, commercial use of a non-commercial model).
11. Infringing another person's copyright or trademark rights, for example by distributing or posting results (Article 5-2(2)).
12. Any other conduct that violates laws or regulations or infringes the rights of others.

## Article 7 (Real-Person Identification Feature)

1. The default is **off**. It is turned on only if you review the summary of these Terms in the settings and consent (Appendix A-1).
2. Processing and storage take place on the Analysis Server you chose. For reference photos, the original photo is not kept; only a face crop and the face feature values (embeddings) are kept. This feature does not send the reference face crops, the face feature values or the identification processing to External Services, and through the images, object crops and addresses that external LLM tools (MCP) hand over for identification runs, by default only images in which every detected face is blurred are handed over (if you consent to Appendix A-7 and turn this off, the images follow the app-screen settings, so the target's face and others may leave unblurred — Article 7-3). However, images showing people's faces may be sent to External Services through other features (Article 9(3)). The app's external LLM quick answer, confirmation with an external vision model and improvement of unknown results confirm your consent and a quote each time (what is sent and the estimated cost — for the quick answer, when the model is not in the price table the estimated cost cannot be calculated and the provider may still charge you; for confirmation with an external vision model and improvement of unknown results, a default estimate when the model has not been measured); an external LLM tool that you connect (MCP) can receive the evidence images of runs that are not identification runs (faces are blurred according to the settings in Article 7-3) and can start a quick answer or an improvement of unknown results (which sends object crops to an external vision model) on your behalf. If you change the settings or the code so that identification data is sent, you are responsible for that.
3. Reference photos are provided by you, and you must record their source (where you obtained them).
4. In result images, the faces of people who are not the identification target are blurred by default. The target's face is not blurred by default so that a person can check the result (paragraph 7), and there is an option to blur the target's face as well. How to turn blurring off, and the scope and limits of blurring, follow Article 7-3.
5. Reference face crops and feature values, and the results of identification runs, are deleted when the Analysis Server cleans up after the retention period (default: 7 days) has passed. The expiry time of a reference person is fixed with the retention period in effect when the person is first registered (a changed retention period applies to persons registered afterwards, and references added to an existing person are deleted together with that person); the results of identification runs are counted with the retention period currently set. The clean-up runs when the server starts and when the person identification status is read or an identification run is prepared (if 10 minutes have passed since the previous clean-up — 30 seconds while something could not be deleted), so it is delayed while the server is off or while no such request comes in. The results of a run that is still in progress are deleted at a clean-up after the run ends. Data that could not be deleted, for example because of a file error, and a clean-up that could not be completed are shown as remaining in the person identification status and in the audit log, and deletion is attempted again at the next clean-up.
6. Face identification on a real-time camera or screen is turned on through a separate setting (default: off) (Appendix A-3).
7. Identification results may contain misidentifications. You must not take action adverse to a person on the basis of a "same person" determination alone.
8. When this feature is turned off, the face crops and feature values of the reference persons and the internet collection candidates are deleted (the audit log remains), and the settings that depend on this feature, such as real-time identification and internet collection, are turned off with it. Runs that were using this feature are asked to stop (it can take a moment until they actually stop). If some data could not be deleted, it is reported as remaining, and this feature is not turned on again until that data has been deleted. The results of past identification runs are not deleted when the feature is turned off; they are deleted according to the retention period in paragraph 5.

## Article 7-2 (Free-Phrase Conditions about People)

1. The default is **off**. It is turned on only if you review Appendix A-5 in the settings and consent. It is a setting independent of real-person identification (Article 7). It cannot be turned on by an automated call such as one from an external LLM.
2. The Software does not itself decide whether a person matches words that are not in the fixed attribute list. It lines up candidates in order of how similar they look; whether they match is settled by you looking at them yourself or by the confirmation of a model you choose. Candidates that have not been confirmed are not counted as results.
3. You decide which words to enter. The Software does not inspect or block the words you enter, and responsibility for what you do with those words lies with you in accordance with Articles 5 and 11. The prohibited conduct of Article 6 applies to this feature as well.
4. If you leave the confirmation to an external model, image crops showing people (which may include faces) are sent to the external service you chose. Each time, the Software obtains consent and confirmation of the estimated cost. If you confirm them yourself, nothing is sent out.
5. The fact that you turned this feature on, and a record of each analysis run with a free phrase about people (when, on which input, with which words), are kept in the audit log.

## Article 7-3 (Face Blurring)

1. The Software shows result images with people's faces blurred, and also blurs faces in the images it sends out. By default, blurring is **on** for all of the following categories (only the face of the target being searched for in a real-person identification run is not blurred by default, so that a person can check the result):
   - App screen: people other than the target in identification runs; the target in identification runs; runs that are not identification runs (including alarm images of the older live search, recorded-video analysis images and review images)
   - Images sent out: images of identification runs (external LLM tools that you connect); other images (external LLM tools that you connect, the external LLM quick answer, confirmation with an external vision model, improvement of unknown results, automatic calibration of the older live search)
2. To turn blurring off (except for the target's face — that blurring is off by default and is turned on and off without consent, Article 7(4)), you must review and consent to Appendix A-6 in the settings (for images of identification runs sent out, Appendix A-7, including entering the typed phrase). It cannot be turned off through automated calls such as an external LLM. No consent is needed to turn blurring back on. Turning it off and turning it back on are recorded in the audit log. When the Terms change, blurring applies again until you consent again (Article 12).
3. Blurring covers only the faces that the Software detected and the head areas of people whose faces were not detected (when there is a person box). Faces that were not detected may not be covered, and this is not complete anonymization. Because head areas are covered, attributes of the head such as a hat, glasses or a mask may not be confirmable in blurred images. In addition, blurring applies only to the images that the Software hands out; programs running on the Analysis Server (including external LLM tools that access the server's addresses or files directly) can obtain unblurred images.
4. The result images of identification runs are made with the settings in effect when the run is carried out. If you turn blurring on later, the copy with all faces blurred is shown; a setting that turns blurring off applies from later runs (the object crops of that run also follow whichever of the run-time settings and the current settings blurs more). Other result images and object crops follow the current settings each time they are viewed. Images of a run that cannot be identified as an identification run or not (a run whose plan record cannot be read) always have all faces blurred.
5. If the face detection model is missing, images that need blurring are not shown or sent (they are not replaced with unblurred images). While blurring of images sent out is on, the automatic calibration of the older live search does not send alarm images to an external model.
6. The following are not blurred: the live view (camera and screen previews, the older live monitor), model processing inside the Analysis Server (detection, identification, confirmation with this PC's vision model), reference faces and internet collection candidates (you need to check them), and the Input Material you added itself.
7. Responsibility for the results of turning blurring off (including faces being sent to External Services) lies with you under Article 5 and Article 11.

## Article 8 (Internet Auto-Collection Feature)

1. The default is **off**. It is turned on only if the Real-Person Identification Feature is on and you separately consent in the settings and type the confirmation phrase yourself (Appendix A-2). It cannot be turned on by an automated call such as one from an external LLM, and such a call cannot start a collection or approve candidates either.
2. The only collection channels are those listed below. The Software does not provide a function that automatically scrapes a particular social media platform, a function that accesses pages that require a login, or a function that searches the internet by face.
   - The official search APIs for openly licensed material (Wikidata, Wikimedia Commons, Openverse)
   - An image search API used with your own credentials
   - Image addresses (URLs) that you write in yourself
3. Collection is for one person (one search term) at a time, and there are upper limits on the number of candidates brought in at one time and on the number of collections per day. There is no function for collecting multiple people at once.
4. Of the collected photos, **only those that you have checked and selected yourself** are used as references. The results of a name search include people with the same name and unrelated people. When you finish the review, the candidate files of that collection, including the candidates you did not select, are deleted; the candidates of a collection you have not reviewed are deleted when the Analysis Server cleans up after 24 hours have passed (the clean-up runs at the times given in Article 7(5), and also when the list of collections is opened). A collection older than 24 hours no longer appears in the list or for review, even if it could not be deleted. This can be delayed, or candidates can remain, while the server is off, while no clean-up request comes in, while the collection is still running, or when there is a file error. A candidate removed from the list may still have files left; candidates that could not be deleted are shown as remaining in the person identification status, and deletion is attempted again at a later clean-up.
5. The search term is sent to the external search service you chose. The search term and the collection details (when, from which service, and how many photos were selected for which reference) are recorded in the audit log.
6. **The legal and ethical responsibility arising from turning on and using this feature (including responsibility relating to portrait rights, copyright, and the processing of personal information and biometric information, and for compliance with the terms of External Services) lies entirely with you, and the Developer bears no responsibility whatsoever for it.**
7. When the feature is turned off, the collection candidates and the references and feature values registered through collection are deleted (the audit log remains). Runs that were using those references are asked to stop. If some data could not be deleted, it is reported as remaining, and this feature is not turned on again until that data has been deleted.
8. References registered through collection are used only while this feature is in effect — while it is off, or until you consent again after the Terms change, they are not used even for recorded video and photos. **In addition, references registered through collection are not used for real-time (camera or screen) identification by default.** To use them for real-time identification as well, you must separately consent in the settings and type the confirmation phrase yourself (Appendix A-4). This combination can amount to surveillance without the knowledge of the person concerned, and all resulting responsibility lies with you in accordance with Articles 5 and 11.

## Article 9 (Models, Data and External Services)

1. Third-party models and data that the Software searches for and downloads are subject to their own licenses.
2. The license information and the "commercial use permitted" assessment that the Software displays are reference information based on public information such as model cards, and are not legal advice. Final verification is your responsibility.
3. If you use an external LLM service, the request text, result figures and part of the evidence images may be sent to that service. The external LLM quick answer sends the input itself (a photo, frames of a video or the video file, or the current frame of a camera or screen). People's faces in images sent out are blurred by default; while they are blurred, the quick answer sends frames instead of the video file, and if you turn this blurring off (Article 7-3), faces are sent as they are. The scope of what is sent is set in the settings and in the quote shown for each request. Processing at the External Service is governed by that service's terms.

## Article 10 (Usage Records)

The Software records on the Analysis Server the time of consent to risk features and the Terms version, the details of use of real-person identification (when, with which reference, and which input was searched), and the details of internet collection (including the search term). This record cannot be turned off. Its purpose is to let you verify that your own use is lawful; it is not sent to the Developer.

## Article 11 (Limitation of Liability)

1. To the maximum extent permitted by law, the Developer is not liable for direct, indirect, incidental or consequential damages arising from the use of, or the inability to use, the Software. This has the same intent as Section 7 (Disclaimer of Warranty) and Section 8 (Limitation of Liability) of the Apache License 2.0.
2. **The Developer bears no responsibility whatsoever for the consequences of you or a third party misusing the Software or using it for a crime.** That responsibility lies with the person who committed the act, in accordance with Article 5.
3. The safeguards of the Software (such as default-off, consent, face blurring, retention period and audit log) are intended to reduce misuse and abuse; they are not a guarantee that misuse or abuse will not occur. If you change the code or the settings to turn off a safeguard, you are responsible for the result as well.

## Article 12 (Changes to the Terms)

1. These Terms may change together with a new version of the Software. The changed Terms are published in the repository, and consent to risk features is obtained again under the changed version.
2. Until you consent again, that risk feature is paused. The settings you turned on and the references remain but are not used, and the retention period continues to apply. You can consent to the changed Terms again or turn the feature off. Turning off real-person identification deletes data as described in Article 7(8), and turning off internet collection deletes data as described in Article 8(7). Turning off only real-time identification, real-time identification with collected references, or free-phrase conditions about people blocks new use of that feature and asks the real-time identification runs and the free-phrase confirmations in progress that use it to stop; it does not delete the stored references or past results. Settings that turned face blurring off apply blurring again until you consent again (Article 7-3).

## Article 13 (Governing Law)

These Terms are construed in accordance with the laws of the Republic of Korea.

## Article 14 (Original Text and Translations)

The reference text of these Terms is the Korean text. A text in another language is a translation provided to help understanding; where it differs from the Korean text, the Korean text prevails.

---

## Appendix A. App Consent Wording

All seven texts contain the same responsibility notice (A-6 and A-7 word it for turning blurring off). The server does not turn a feature on unless the consent value (including the Terms version) is present. In the app settings, these features appear under the following names (the consent titles below keep the names used in these Terms):

| Consent | Switch name in the app |
|---|---|
| A-1 | Person identification |
| A-2 | Internet photo collection for a person |
| A-3 | Real-time camera/screen identification |
| A-4 | Real-time identification with collected references |
| A-5 | Free-phrase conditions about people |
| A-6 | Face blurring (app screen: people other than the target, runs that are not identification runs; other images sent out) |
| A-7 | Face blurring (images of identification runs sent out) |

### A-1. Turning on real-person identification
`consent_key: identity` · typed phrase: none

**Title**: You are turning on real-person identification

This feature finds a real person by their face and determines whether someone is the same person. A face is personal information (biometric information) protected by law.
- Use it only when you have the consent of the person recorded, or a legal basis.
- Processing takes place on the Analysis Server you chose (it may be a different device from the computer on which you use the app), and the reference faces and face feature values used for identification are not sent to External Services. App features that send images to an external model, such as the quick answer and confirmation with an external vision model, ask for consent separately each time, and an external LLM tool that you connect (MCP) can receive the evidence images of runs that are not identification runs (faces are blurred according to the blur settings; blurred by default) and can start a quick answer or an improvement of unknown results on your behalf (Article 7(2) of the Terms).
- Results can be wrong. Do not disadvantage a person on the basis of a result alone.
- When, with which reference, and which input was searched is recorded in the Analysis Server's audit log, and this log cannot be turned off.

**Responsibility notice**
- **All legal and ethical responsibility arising from turning on and using this feature lies with you, the user.**
- **If you use this feature for a crime or an unlawful act (such as stalking, harassment, intimidation, disclosure of a person's personal details, or processing of illegally filmed material), all resulting civil, criminal and administrative liability lies with you, the user who committed the act.**
- **The Developer and contributors do not know and cannot control what you do with this Software, and bear no responsibility for any damage, dispute or penalty arising from your use or misuse.**

☐ I have read and agree to Article 5 (Your Responsibilities), Article 6 (Prohibited Conduct), Article 7 and Article 11 (Limitation of Liability) of the Terms (v0.4).
[Cancel] [Agree and turn on]

### A-2. Turning on automatic collection of photos of a person from the internet
`consent_key: collect` · typed phrase: required

**Title**: You are turning on automatic collection of photos of a person from the internet

This feature uses a search term you enter (such as a name) to find photos of a person on the internet and brings them in as reference candidates for real-person identification.
- The person whose photos are collected does not know about it. Laws on portrait rights, personal information and biometric information differ from country to country, and in some regions this kind of collection may itself be prohibited.
- Search results include people with the same name and other people. Only the photos that you have checked and selected yourself are used as references. If you select wrongly, you will end up searching for the wrong person.
- The search term is sent to the external search service you chose, and the search term and the collection details are recorded in the Analysis Server's audit log.
- Complying with the terms and copyright of the search service and of the sites where the photos are posted is your responsibility.
- Do not use it to indiscriminately build up face data on multiple people. Collection is for one person at a time.

**Responsibility notice**
- **All legal and ethical responsibility arising from turning on and using this feature lies with you, the user.**
- **If you use this feature for a crime or an unlawful act (such as stalking, harassment, intimidation, disclosure of a person's personal details, or processing of illegally filmed material), all resulting civil, criminal and administrative liability lies with you, the user who committed the act.**
- **The Developer and contributors do not know and cannot control what you do with this Software, and bear no responsibility for any damage, dispute or penalty arising from your use or misuse.**

☐ I understand the above and Article 6 (Prohibited Conduct), Article 8 and Article 11 (Limitation of Liability) of the Terms (v0.4), and I agree that all responsibility lies with me.
To confirm, type the confirmation phrase shown, **I agree**, in the box below, exactly as shown: [__________]
[Cancel] [Agree and turn on]

### A-3. Turning on real-time camera/screen face identification
`consent_key: realtime` · typed phrase: none

**Title**: You are turning on real-time camera/screen face identification

Identifies people in real time in live camera and screen video.
- Real-time biometric identification in public places is prohibited or requires authorization in many countries.
- Check the laws and regulations and the notice obligations (for example, CCTV notice signs) that apply at the place of installation.
- Using it to watch a specific person without that person's knowledge can amount to stalking or unlawful surveillance.

**Responsibility notice**
- **All legal and ethical responsibility arising from turning on and using this feature lies with you, the user.**
- **If you use this feature for a crime or an unlawful act (such as stalking, harassment, intimidation, disclosure of a person's personal details, or processing of illegally filmed material), all resulting civil, criminal and administrative liability lies with you, the user who committed the act.**
- **The Developer and contributors do not know and cannot control what you do with this Software, and bear no responsibility for any damage, dispute or penalty arising from your use or misuse.**

☐ I have read and agree to Article 6 (Prohibited Conduct), Article 7(6) and Article 11 (Limitation of Liability) of the Terms (v0.4).
[Cancel] [Agree and turn on]

### A-4. Turning on real-time identification with collected references
`consent_key: collected_realtime` · typed phrase: required

**Title**: You are turning on real-time identification with collected references

Uses reference photos that were collected from the internet and registered to find that person in real time in live camera and screen video.
- This combination makes it possible to watch, through a camera, a person of whom you do not have a single photo. It is the use closest to surveillance or stalking without the knowledge of the person concerned.
- Legitimate examples: checking on which broadcasts or media a public figure appears and how much; finding a missing person (together with the relevant authorities). If your purpose is not of this kind, do not turn it on.
- Even when this is off, searching recorded video and photos works (while internet collection is on), and real-time identification works with references you added yourself.
- Real-time biometric identification in public places is prohibited or requires authorization in many countries.

**Responsibility notice**
- **All legal and ethical responsibility arising from turning on and using this feature lies with you, the user.**
- **If you use this feature for a crime or an unlawful act (such as stalking, harassment, intimidation, disclosure of a person's personal details, or processing of illegally filmed material), all resulting civil, criminal and administrative liability lies with you, the user who committed the act.**
- **The Developer and contributors do not know and cannot control what you do with this Software, and bear no responsibility for any damage, dispute or penalty arising from your use or misuse.**

☐ I understand the above and Article 6 (Prohibited Conduct), Article 7(6), Article 8(8) and Article 11 (Limitation of Liability) of the Terms (v0.4), and I agree that all responsibility lies with me.
To confirm, type the confirmation phrase shown, **I agree**, in the box below, exactly as shown: [__________]
[Cancel] [Agree and turn on]

### A-5. Turning on free-phrase conditions about people
`consent_key: person_phrases` · typed phrase: none

**Title**: You are turning on free-phrase conditions about people

This feature lets you pick out people in photos and video with words that are not in the fixed attribute list, such as "a person wearing rain boots" or "a person lying down". It is a different feature from finding out who someone is by their face (real-person identification), and it is turned on separately.
- The Software does not itself decide whether a person matches those words. It only lines up candidates in order of how similar they look; whether they match is settled by you looking at them yourself or by the confirmation of a model you choose. Candidates that have not been confirmed are not counted as results.
- You decide which words to enter, and the Software does not inspect or block the words you enter. Inferring sensitive characteristics such as race or ethnicity, political or religious views, health or sexual orientation from appearance, classifying or discriminating against people on the basis of such inference, and tracking or monitoring a specific individual without consent or a legal basis are conduct prohibited by Article 6 of the Terms.
- A judgment made from appearance can be wrong. Do not disadvantage a person on the basis of the result alone.
- If you leave the confirmation to an external model, image crops showing people (which may include faces) are sent to the external service you chose. Each time, separate consent and confirmation of the estimated cost are obtained. If you confirm them yourself, nothing is sent out.
- The fact that you turned this feature on, and a record of each analysis run with a free phrase about people (when, on which input, with which words), are kept in the Analysis Server's audit log, and this log cannot be turned off.

**Responsibility notice**
- **All legal and ethical responsibility arising from turning on and using this feature lies with you, the user.**
- **If you use this feature for a crime or an unlawful act (such as stalking, harassment, intimidation, disclosure of a person's personal details, or processing of illegally filmed material), all resulting civil, criminal and administrative liability lies with you, the user who committed the act.**
- **The Developer and contributors do not know and cannot control what you do with this Software, and bear no responsibility for any damage, dispute or penalty arising from your use or misuse.**

☐ I understand the above and Article 5 (Your Responsibilities), Article 6 (Prohibited Conduct), Article 7-2 and Article 11 (Limitation of Liability) of the Terms (v0.4), and I agree that all responsibility lies with me.
[Cancel] [Agree and turn on]

### A-6. Turning off face blurring
`consent_key: face_unblur` · typed phrase: none

**Title**: You are turning off face blurring

In result images or images sent out, the faces of people in the categories you turn off are shown or sent as they are, without blurring. A face is personal information protected by law.
- Turn it off only when you have the consent of the people recorded, or a legal basis.
- If you turn off blurring on the app screen, anyone who views result images in the app can see the faces. Take care when sharing your screen or when saving or passing on images.
- If you turn off blurring of images sent out, people's faces are sent as they are to External Services (external LLM tools that you connect, the external LLM quick answer, confirmation with an external vision model, improvement of unknown results, automatic calibration of the live search). How that service handles the images it receives (including whether it uses them for training) is governed by that service's terms, and images that have been sent cannot be taken back.
- The result images of real-person identification runs are made with the settings in effect when the run is carried out. A setting that turns blurring off applies from later runs, and if you turn blurring on again, past runs are also shown as the copy with all faces blurred.
- For images of runs that are not identification runs, alarm, recorded-video analysis and review images of the older live search, and other images sent out, turning blurring off applies at once, including past images already stored (an external LLM tool that you connect can then receive the images of past runs unblurred).
- You can turn blurring on again at any time. Turning it off and on is recorded in the Analysis Server's audit log, and this log cannot be turned off.

**Responsibility notice**
- **All legal and ethical responsibility arising from turning off face blurring and using the Software that way lies with you, the user.**
- **If you use unblurred images for a crime or an unlawful act (such as stalking, harassment, intimidation, disclosure of a person's personal details, or processing of illegally filmed material), all resulting civil, criminal and administrative liability lies with you, the user who committed the act.**
- **The Developer and contributors do not know and cannot control what you do with this Software, and bear no responsibility for any damage, dispute or penalty arising from your use or misuse.**

☐ I understand the above and Article 5 (Your Responsibilities), Article 6 (Prohibited Conduct), Article 7-3 and Article 11 (Limitation of Liability) of the Terms (v0.4), and I agree that all responsibility lies with me.
[Cancel] [Agree and turn off blurring]

### A-7. Sending images of identification runs out without blurring
`consent_key: face_unblur_identity_out` · typed phrase: required

**Title**: You are sending images of real-person identification runs out without blurring

External LLM tools that you connect (MCP) receive the result images and object crops of real-person identification runs as images that follow the app-screen settings, instead of copies with all faces blurred. The face of the target being searched for (when target-face blurring is off, which is the default) and the faces of other people whose blurring you turned off on the app screen are sent to External Services.
- A result found by face is the result of processing biometric information. Do not turn this off unless you have the consent of the person searched for and of the people recorded, or a legal basis.
- How that service handles the images it receives (including whether it uses them for training) is governed by that service's terms, and images that have been sent cannot be taken back.
- If you turn it on again, only copies with all faces blurred are sent from then on. Turning it off and on is recorded in the Analysis Server's audit log, and this log cannot be turned off.

**Responsibility notice**
- **All legal and ethical responsibility arising from turning off face blurring and using the Software that way lies with you, the user.**
- **If you use unblurred images for a crime or an unlawful act (such as stalking, harassment, intimidation, disclosure of a person's personal details, or processing of illegally filmed material), all resulting civil, criminal and administrative liability lies with you, the user who committed the act.**
- **The Developer and contributors do not know and cannot control what you do with this Software, and bear no responsibility for any damage, dispute or penalty arising from your use or misuse.**

☐ I understand the above and Article 5 (Your Responsibilities), Article 6 (Prohibited Conduct), Article 7, Article 7-3 and Article 11 (Limitation of Liability) of the Terms (v0.4), and I agree that all responsibility lies with me.
To confirm, type the confirmation phrase shown, **I agree**, in the box below, exactly as shown: [__________]
[Cancel] [Agree and turn off blurring]

---

## Appendix B. Responsible Use — Recommended Use Examples (for `RESPONSIBLE_USE.md`)

- In video showing yourself, or a family member or acquaintance who has consented, finding the scenes in which that person appears
- Workplace safety management (such as checking that hard hats are worn) — inform workers in advance, and use it without identifying people
- Finding a lost item or vehicle; searching recordings from a camera you own
- Searching for a missing person is done together with the relevant authorities (including where internet collection and real-time identification are used together)
- Finding the scenes in which a public figure appears in public video (news, YouTube) — do not use the result to intrude on private life

## Server consent reference

<details>
<summary>Read the seven current Korean server consent texts: A-1 to A-7</summary>

The following is the approved Korean Appendix A, preserved verbatim for comparison with the server. Its original wording and tone are intentional. The fields are quotations, not an interactive consent form or a request to sign this document. The English translation above helps reading; the app must display the actual wording supplied by the connected server.

## 부록 A. 앱 동의 문구

일곱 문구 모두 같은 책임 고지를 담는다(A-6 · A-7 은 흐림을 '끄는' 일에 맞춘 글이다). 서버는 동의 값(약관 버전 포함)이 없으면 기능을 켜지 않는다. 앱의 설정 화면에서는 이 기능들을 다음 이름으로 보인다(동의 창 제목은 이 약관의 이름을 그대로 쓴다).

| 동의 | 앱의 스위치 이름 |
|---|---|
| A-1 | 인물 식별 |
| A-2 | 인터넷 인물 사진 수집 |
| A-3 | 카메라·화면 실시간 식별 |
| A-4 | 수집한 참조로 실시간 식별 |
| A-5 | 사람에 대한 자유 문구 조건 |
| A-6 | 얼굴 흐림(앱 화면의 대상이 아닌 사람 · 인물 식별이 아닌 실행, 밖으로 보내는 그 밖의 그림) |
| A-7 | 얼굴 흐림(밖으로 보내는 인물 식별 실행의 그림) |

### A-1. 실존 인물 식별 켜기
**제목**: 실존 인물 식별을 켭니다

이 기능은 얼굴로 실제 사람을 찾고, 같은 사람인지 판정합니다. 얼굴은 법으로 보호되는 개인정보(생체정보)입니다.
- 촬영된 사람의 동의나 법적 근거가 있을 때만 쓰세요.
- 처리는 사용자가 고른 분석 서버에서 하며(앱을 쓰는 컴퓨터와 다른 기기일 수 있습니다), 식별에 쓰는 참조 얼굴과 얼굴 특징값은 외부 서비스로 보내지 않습니다. 빠른 답·외부 비전 모델 확인처럼 그림을 외부 모델로 보내는 앱 기능은 그때마다 따로 동의를 받고, 연결한 외부 LLM 도구(MCP)는 식별이 아닌 실행의 근거 그림을 받을 수 있으며(얼굴은 흐림 설정대로 — 기본은 흐림) 사용자를 대신해 빠른 답·모름 개선을 시작할 수 있습니다(약관 제7조 2항).
- 결과는 틀릴 수 있습니다. 결과만으로 사람에게 불이익을 주지 마세요.
- 언제, 어떤 참조로, 어떤 입력을 검색했는지가 분석 서버의 감사 기록에 남고, 이 기록은 끌 수 없습니다.

**책임 고지**
- **이 기능을 켜고 사용하는 데 따른 모든 법적·윤리적 책임은 사용자 본인에게 있습니다.**
- **이 기능을 범죄나 불법 행위(스토킹·괴롭힘·협박·신상 공개·불법 촬영물 처리 등)에 쓰면, 그에 따른 민사·형사·행정상 모든 책임은 그 행위를 한 사용자 본인에게 있습니다.**
- **개발자와 기여자는 사용자가 이 소프트웨어로 무엇을 하는지 알지 못하고 통제할 수 없으며, 사용자의 사용이나 악용으로 생긴 어떠한 손해·분쟁·처벌에도 책임지지 않습니다.**

☐ 약관(v0.4) 제5조(사용자의 책임), 제6조(금지 행위), 제7조, 제11조(책임의 제한)를 읽었고 동의합니다.
[취소] [동의하고 켜기]

### A-2. 인터넷에서 인물 사진 자동 수집 켜기
**제목**: 인터넷 인물 사진 자동 수집을 켭니다

이 기능은 사용자가 넣은 검색어(이름 등)로 인터넷에서 사람의 사진을 찾아, 실존 인물 식별의 참조 후보로 가져옵니다.
- 사진이 수집되는 사람은 이 사실을 알지 못합니다. 초상권·개인정보·생체정보에 관한 법은 나라마다 다르며, 지역에 따라 이런 수집 자체가 금지될 수 있습니다.
- 검색 결과에는 동명이인이나 다른 사람이 섞입니다. 사용자가 직접 확인해 고른 사진만 참조로 쓰입니다. 잘못 고르면 엉뚱한 사람을 찾게 됩니다.
- 검색어는 사용자가 고른 외부 검색 서비스로 전송되고, 검색어와 수집 내역은 분석 서버의 감사 기록에 남습니다.
- 검색 서비스와 사진이 올라온 사이트의 약관·저작권을 지키는 것은 사용자의 책임입니다.
- 여러 사람의 얼굴 자료를 무차별로 쌓는 데 쓰지 마세요. 한 번에 한 사람만 수집합니다.

**책임 고지**
- **이 기능을 켜고 사용하는 데 따른 모든 법적·윤리적 책임은 사용자 본인에게 있습니다.**
- **이 기능을 범죄나 불법 행위(스토킹·괴롭힘·협박·신상 공개·불법 촬영물 처리 등)에 쓰면, 그에 따른 민사·형사·행정상 모든 책임은 그 행위를 한 사용자 본인에게 있습니다.**
- **개발자와 기여자는 사용자가 이 소프트웨어로 무엇을 하는지 알지 못하고 통제할 수 없으며, 사용자의 사용이나 악용으로 생긴 어떠한 손해·분쟁·처벌에도 책임지지 않습니다.**

☐ 위 내용과 약관(v0.4) 제6조(금지 행위), 제8조, 제11조(책임의 제한)를 이해했으며, 모든 책임이 저에게 있음에 동의합니다.
확인을 위해 아래 칸에 **동의합니다** 를 입력하세요: [__________]
[취소] [동의하고 켜기]

### A-3. 카메라·화면 실시간 얼굴 식별 켜기
**제목**: 카메라·화면 실시간 얼굴 식별을 켭니다

라이브 카메라·화면 영상에서 실시간으로 사람을 식별합니다.
- 공개된 장소에서의 실시간 생체 식별은 많은 나라에서 금지되거나 허가가 필요합니다.
- 설치 장소의 법령과 안내 의무(예: CCTV 안내판)를 확인하세요.
- 당사자가 모르는 사이에 특정인을 지켜보는 데 쓰면 스토킹·불법 감시가 될 수 있습니다.

**책임 고지**
- **이 기능을 켜고 사용하는 데 따른 모든 법적·윤리적 책임은 사용자 본인에게 있습니다.**
- **이 기능을 범죄나 불법 행위(스토킹·괴롭힘·협박·신상 공개·불법 촬영물 처리 등)에 쓰면, 그에 따른 민사·형사·행정상 모든 책임은 그 행위를 한 사용자 본인에게 있습니다.**
- **개발자와 기여자는 사용자가 이 소프트웨어로 무엇을 하는지 알지 못하고 통제할 수 없으며, 사용자의 사용이나 악용으로 생긴 어떠한 손해·분쟁·처벌에도 책임지지 않습니다.**

☐ 약관(v0.4) 제6조(금지 행위), 제7조 6항, 제11조(책임의 제한)를 읽었고 동의합니다.
[취소] [동의하고 켜기]

### A-4. 수집한 참조로 실시간 식별 켜기
**제목**: 수집한 참조로 실시간 식별을 켭니다

인터넷에서 수집해 등록한 참조 사진으로, 라이브 카메라·화면 영상에서 그 사람을 실시간으로 찾습니다.
- 이 조합은 사진 한 장 갖고 있지 않은 사람을 카메라로 지켜볼 수 있게 합니다. 당사자가 모르는 감시·스토킹에 가장 가까운 사용입니다.
- 정당한 예: 공인이 어느 방송·매체에 얼마나 나오는지 확인하기, 실종자 찾기(관계 기관과 함께). 이런 목적이 아니면 켜지 마세요.
- 꺼져 있어도 녹화된 영상·사진에서 찾기는 되고(인터넷 수집이 켜져 있을 때), 직접 넣은 참조로는 실시간 식별이 됩니다.
- 공개된 장소에서의 실시간 생체 식별은 많은 나라에서 금지되거나 허가가 필요합니다.

**책임 고지**
- **이 기능을 켜고 사용하는 데 따른 모든 법적·윤리적 책임은 사용자 본인에게 있습니다.**
- **이 기능을 범죄나 불법 행위(스토킹·괴롭힘·협박·신상 공개·불법 촬영물 처리 등)에 쓰면, 그에 따른 민사·형사·행정상 모든 책임은 그 행위를 한 사용자 본인에게 있습니다.**
- **개발자와 기여자는 사용자가 이 소프트웨어로 무엇을 하는지 알지 못하고 통제할 수 없으며, 사용자의 사용이나 악용으로 생긴 어떠한 손해·분쟁·처벌에도 책임지지 않습니다.**

☐ 위 내용과 약관(v0.4) 제6조(금지 행위), 제7조 6항, 제8조 8항, 제11조(책임의 제한)를 이해했으며, 모든 책임이 저에게 있음에 동의합니다.
확인을 위해 아래 칸에 **동의합니다** 를 입력하세요: [__________]
[취소] [동의하고 켜기]

### A-5. 사람에 대한 자유 문구 조건 켜기
**제목**: 사람에 대한 자유 문구 조건을 켭니다

이 기능은 '장화를 신은 사람', '누워 있는 사람'처럼 정해진 속성 목록에 없는 말로 사진·영상 속 사람을 고르게 합니다. 얼굴로 누구인지 알아내는 기능(실존 인물 식별)과는 다른 기능이며, 따로 켭니다.
- 소프트웨어는 그 말에 맞는지 스스로 판정하지 않습니다. 비슷해 보이는 순서로 후보를 늘어놓을 뿐이고, 맞는지는 사용자가 직접 보거나 사용자가 고른 모델의 확인으로 정해집니다. 확인하지 않은 후보는 결과로 세지 않습니다.
- 어떤 말을 넣을지는 사용자가 정하며, 소프트웨어는 넣은 말을 검사하거나 막지 않습니다. 인종·민족, 정치적·종교적 견해, 건강, 성적 지향 같은 민감한 특성을 겉모습으로 추론하거나 그 추론으로 사람을 분류·차별하는 것, 동의나 법적 근거 없이 특정 개인을 추적·감시하는 것은 약관 제6조가 금지하는 행위입니다.
- 겉모습으로 한 판단은 틀릴 수 있습니다. 결과만으로 사람에게 불이익을 주지 마세요.
- 확인을 외부 모델에 맡기면 사람이 찍힌 그림 조각(얼굴이 들어갈 수 있습니다)이 사용자가 고른 외부 서비스로 전송됩니다. 그때마다 따로 동의와 예상 비용 확인을 받습니다. 직접 확인하면 밖으로 나가지 않습니다.
- 이 기능을 켠 사실과, 사람에 대한 자유 문구로 분석을 실행한 기록(언제, 어떤 입력에, 어떤 말로)이 분석 서버의 감사 기록에 남고, 이 기록은 끌 수 없습니다.

**책임 고지**
- **이 기능을 켜고 사용하는 데 따른 모든 법적·윤리적 책임은 사용자 본인에게 있습니다.**
- **이 기능을 범죄나 불법 행위(스토킹·괴롭힘·협박·신상 공개·불법 촬영물 처리 등)에 쓰면, 그에 따른 민사·형사·행정상 모든 책임은 그 행위를 한 사용자 본인에게 있습니다.**
- **개발자와 기여자는 사용자가 이 소프트웨어로 무엇을 하는지 알지 못하고 통제할 수 없으며, 사용자의 사용이나 악용으로 생긴 어떠한 손해·분쟁·처벌에도 책임지지 않습니다.**

☐ 위 내용과 약관(v0.4) 제5조(사용자의 책임), 제6조(금지 행위), 제7조의2, 제11조(책임의 제한)를 이해했으며, 모든 책임이 저에게 있음에 동의합니다.
[취소] [동의하고 켜기]

### A-6. 얼굴 흐림 끄기
**제목**: 얼굴 흐림을 끕니다

결과 그림이나 밖으로 보내는 그림에서, 끄는 분류의 사람 얼굴을 흐리지 않고 그대로 보이거나 보냅니다. 얼굴은 법으로 보호되는 개인정보입니다.
- 찍힌 사람의 동의나 법적 근거가 있을 때만 끄세요.
- 앱 화면의 흐림을 끄면 앱에서 결과 그림을 보는 누구에게나 얼굴이 보입니다. 화면을 공유하거나 그림을 저장·전달할 때 주의하세요.
- 밖으로 보내는 그림의 흐림을 끄면 사람의 얼굴이 그대로 외부 서비스(연결한 외부 LLM 도구, 외부 LLM 빠른 답, 외부 비전 모델 확인, 모름 개선, 실시간 수색의 자동 보정)로 전송됩니다. 받은 그림을 그 서비스가 어떻게 다루는지(학습에 쓰는지 등)는 그 서비스의 약관을 따르며, 보낸 그림은 되돌릴 수 없습니다.
- 인물 식별 실행의 결과 그림은 실행할 때의 설정으로 만들어집니다. 끈 설정은 그 뒤의 실행부터 적용되고, 다시 켜면 지난 실행도 모든 얼굴을 흐린 사본으로 보입니다.
- 인물 식별이 아닌 실행의 그림 · 옛 실시간 수색과 녹화 분석 · 검수 그림 · 밖으로 보내는 그 밖의 그림은 끄는 즉시 이미 저장된 지난 그림에도 적용됩니다(연결한 외부 LLM 도구가 지난 실행의 그림도 흐리지 않은 채 받을 수 있습니다).
- 흐림은 언제든 다시 켤 수 있습니다. 끄고 켠 기록은 분석 서버의 감사 기록에 남고, 이 기록은 끌 수 없습니다.

**책임 고지**
- **얼굴 흐림을 끄고 사용하는 데 따른 모든 법적·윤리적 책임은 사용자 본인에게 있습니다.**
- **흐리지 않은 그림을 범죄나 불법 행위(스토킹·괴롭힘·협박·신상 공개·불법 촬영물 처리 등)에 쓰면, 그에 따른 민사·형사·행정상 모든 책임은 그 행위를 한 사용자 본인에게 있습니다.**
- **개발자와 기여자는 사용자가 이 소프트웨어로 무엇을 하는지 알지 못하고 통제할 수 없으며, 사용자의 사용이나 악용으로 생긴 어떠한 손해·분쟁·처벌에도 책임지지 않습니다.**

☐ 위 내용과 약관(v0.4) 제5조(사용자의 책임), 제6조(금지 행위), 제7조의3, 제11조(책임의 제한)를 이해했으며, 모든 책임이 저에게 있음에 동의합니다.
[취소] [동의하고 흐림 끄기]

### A-7. 인물 식별 실행의 그림을 흐리지 않고 밖으로 보내기
**제목**: 인물 식별 실행의 그림을 흐리지 않고 밖으로 보냅니다

연결한 외부 LLM 도구(MCP)가 인물 식별 실행의 결과 그림과 대상 조각을, 모든 얼굴을 흐린 사본 대신 앱 화면 설정대로의 그림으로 받습니다. 찾는 대상의 얼굴(찾는 대상 얼굴 흐림이 꺼져 있으면 — 기본)과, 앱 화면에서 흐림을 끈 다른 사람의 얼굴이 외부 서비스로 나갑니다.
- 얼굴로 찾은 결과는 생체정보를 처리한 결과입니다. 찾는 사람과 찍힌 사람의 동의나 법적 근거가 없다면 끄지 마세요.
- 받은 그림을 그 서비스가 어떻게 다루는지(학습에 쓰는지 등)는 그 서비스의 약관을 따르며, 보낸 그림은 되돌릴 수 없습니다.
- 다시 켜면 그 뒤로는 모든 얼굴을 흐린 사본만 나갑니다. 끄고 켠 기록은 분석 서버의 감사 기록에 남고, 이 기록은 끌 수 없습니다.

**책임 고지**
- **얼굴 흐림을 끄고 사용하는 데 따른 모든 법적·윤리적 책임은 사용자 본인에게 있습니다.**
- **흐리지 않은 그림을 범죄나 불법 행위(스토킹·괴롭힘·협박·신상 공개·불법 촬영물 처리 등)에 쓰면, 그에 따른 민사·형사·행정상 모든 책임은 그 행위를 한 사용자 본인에게 있습니다.**
- **개발자와 기여자는 사용자가 이 소프트웨어로 무엇을 하는지 알지 못하고 통제할 수 없으며, 사용자의 사용이나 악용으로 생긴 어떠한 손해·분쟁·처벌에도 책임지지 않습니다.**

☐ 위 내용과 약관(v0.4) 제5조(사용자의 책임), 제6조(금지 행위), 제7조, 제7조의3, 제11조(책임의 제한)를 이해했으며, 모든 책임이 저에게 있음에 동의합니다.
확인을 위해 아래 칸에 **동의합니다** 를 입력하세요: [__________]
[취소] [동의하고 흐림 끄기]


</details>

[Responsible use](RESPONSIBLE_USE.md) · [Security](SECURITY.md) · [Home](README.md)
