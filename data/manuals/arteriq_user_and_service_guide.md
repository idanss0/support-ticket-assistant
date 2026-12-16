# ArteriQ Workstation 4.2 - User and Service Guide

FICTIONAL PRODUCT. ArteriQ Workstation and Northwind Cardio Imaging are invented for a student project (AI developers course, Hebrew University, 2026). This guide was written from general public knowledge of cath lab workflows and the DICOM standard. It describes no real product, and it must not be used for any clinical purpose.

Document number: NCI-AQ-UG-4.2-EN, revision A, December 2026.

## 1. About This Guide

### 1.1 Who this guide is for
This guide is for three groups of readers:
- Cath lab staff (cardiologists, nurses, radiographers) who run analyses during and after procedures.
- Hospital IT and PACS administrators who install, connect and maintain the workstation.
- Northwind support engineers and certified service partners.

Chapters 2 to 8 describe normal use. Chapters 9 to 12 cover maintenance, error codes, troubleshooting and how to contact support.

### 1.2 Intended use
ArteriQ Workstation is software for quantitative analysis of X-ray angiography (XA) images of the coronary and peripheral vessels. It measures vessel dimensions (Quantitative Coronary Angiography, QCA) and left ventricular volumes from contrast ventriculograms (LV analysis).

ArteriQ provides measurements only. All diagnosis and treatment decisions remain the responsibility of the qualified physician. ArteriQ does not recommend treatment, and its measurements must always be reviewed by the physician against the original images.

### 1.3 Safety notices used in this guide
- WARNING: a situation that can lead to a wrong measurement or a delay in patient care if ignored.
- CAUTION: a situation that can lead to data loss or a system that does not work.
- NOTE: useful information.

WARNING: Never use ArteriQ as the only basis for a clinical decision. If the software behaves unexpectedly during a procedure, stop using it and continue the procedure with the angiography system's own tools.

WARNING: Support staff, including Northwind support engineers, do not answer clinical questions such as the meaning of a measurement for a specific patient. Clinical questions go to the treating physician.

## 2. System Overview

### 2.1 Components
An ArteriQ installation has three parts:
1. ArteriQ Workstation: the analysis application, installed on a PC in the cath lab control room or in a reading room.
2. ArteriQ Node service: a background Windows service on the same PC that receives DICOM images, stores them in the local cache and sends results out.
3. Northwind License Service: either the cloud license service or, for sites without internet access, a local license file.

### 2.2 How ArteriQ fits in the cath lab
1. The angiography system acquires the runs during the procedure.
2. The angiography system (or the PACS) sends the XA series to ArteriQ by DICOM C-STORE.
3. The ArteriQ Node service stores the images in the local cache and shows the study in the Study List.
4. The user analyzes the images and creates a report.
5. ArteriQ sends the report and result images to the PACS as DICOM Secondary Capture and Encapsulated PDF objects.
6. Optionally, ArteriQ queries the Modality Worklist to match patient details.

### 2.3 Modules
- QCA: diameter and length measurement of a vessel segment, reference diameter, percent diameter stenosis.
- LV Analysis: end-diastolic and end-systolic volumes and ejection fraction from a ventriculogram.
- Report Designer: report templates and export.

### 2.4 Software versions
This guide covers version 4.2.x. The version number is shown in Help > About. Always give the full version (for example 4.2.3 build 1187) when you contact support.

## 3. System Requirements

### 3.1 Hardware
| Item | Minimum | Recommended |
| --- | --- | --- |
| CPU | 4 cores, 2.5 GHz | 8 cores, 3.0 GHz |
| Memory | 16 GB | 32 GB |
| Disk for image cache | 500 GB SSD | 1 TB SSD |
| Graphics | 2 GB, DirectX 12 | 4 GB, DirectX 12 |
| Display | 1920 x 1080 | 2560 x 1440, medical grade |
| Network | 1 Gbit/s Ethernet | 1 Gbit/s Ethernet |

### 3.2 Software
- Windows 11 Enterprise or Windows 10 Enterprise LTSC 2021, 64-bit.
- .NET runtime 8 (installed by the ArteriQ installer).
- Antivirus must exclude the image cache folder (default D:\ArteriQ\Cache) and the database folder (default C:\ProgramData\ArteriQ\Db). Scanning these folders slows image loading and can lock files (see error AQ-905).

### 3.3 Network ports
| Purpose | Default port | Direction |
| --- | --- | --- |
| DICOM receive (Node service) | TCP 11112 | Inbound |
| DICOM send to PACS | PACS port (often 104 or 11112) | Outbound |
| Modality Worklist query | Worklist server port | Outbound |
| Cloud license service | TCP 443 to license.northwind-cardio.example | Outbound |

CAUTION: If the hospital firewall blocks TCP 11112 inbound, images from the angiography system never arrive and no error appears on the workstation. Check with Verification (C-ECHO) as described in section 7.4.

## 4. Installation and Updates

### 4.1 Before you install
1. Confirm the PC meets the requirements in chapter 3.
2. Get the license key or license file from Northwind.
3. Get from the PACS administrator: the PACS AE title, IP address and port.
4. Choose the AE title for ArteriQ (default ARTERIQ). AE titles are case sensitive and up to 16 characters.

### 4.2 Installing
1. Sign in to Windows with a local administrator account.
2. Run ArteriQ_Setup_4.2.x.exe and accept the license agreement.
3. Choose the installation folder and the image cache folder. Put the cache on the SSD data disk, not on the system disk.
4. When the installer finishes, it starts the ArteriQ Node service. Check in Windows Services that "ArteriQ Node" is Running and set to Automatic.
5. Start ArteriQ Workstation. The license activation window opens (chapter 5).

### 4.3 Updating to a new version
1. Make sure no analysis is open and no images are being received. Do not update during a procedure day.
2. Back up the database (section 9.4).
3. Run the new installer. It stops the Node service, updates the files and starts the service again.
4. After the update, run Verification (C-ECHO) to the PACS and open one study to confirm the system works.

CAUTION: Updates from 3.x to 4.x migrate the database. The migration can take up to 30 minutes on a large cache. Do not turn off the PC during the migration. If the migration is interrupted, the workstation shows error AQ-907 on start.

### 4.4 Uninstalling
Use Windows Settings > Apps. Uninstalling keeps the image cache and the database. Delete them manually only after you confirm that all reports were sent to the PACS.

## 5. Licensing

### 5.1 License types
- Node-locked license: bound to one PC (hardware ID). Used by most sites.
- Floating license: a number of concurrent users served from a local license server.
- Trial license: 30 days, all modules, watermark "NOT FOR CLINICAL USE" on reports.

Each module (QCA, LV Analysis) is licensed separately. A module that is not licensed is greyed out in the menu.

### 5.2 Online activation
1. In the activation window, enter the license key.
2. Click Activate. ArteriQ contacts the cloud license service over HTTPS (port 443).
3. When activation succeeds, the window shows the licensed modules and the expiry date.

### 5.3 Offline activation
Use offline activation when the PC has no internet access.
1. In the activation window, click Offline activation > Create request file. Save the .req file to a USB drive.
2. Send the .req file to Northwind support from a PC with internet access.
3. Northwind returns a .lic file. Copy it to the workstation and click Offline activation > Load license file.

### 5.4 Expiry warnings
ArteriQ shows a yellow banner 30 days before a license expires and a red banner 7 days before. When a license expires, the module stops opening new analyses. Analyses that are already open can be completed and saved.

### 5.5 Moving a license to a new PC
A node-locked license is tied to the hardware ID. Replacing the motherboard or moving to a new PC requires a license transfer. Deactivate the license on the old PC first (Help > License > Deactivate) if the old PC still works. If it does not, contact support with the old and the new hardware IDs.

## 6. User Accounts and Access

### 6.1 Roles
| Role | Can do |
| --- | --- |
| Analyst | Open studies, run analyses, create reports |
| Physician | All Analyst actions, approve and sign reports |
| Administrator | All of the above, plus settings, DICOM nodes and user management |
| Service | Log access and diagnostics, no access to patient data views |

### 6.2 Sign-in methods
- Local accounts, managed in Settings > Users.
- Windows / Active Directory sign-in, enabled in Settings > Security > Directory sign-in. Users sign in with their hospital account. AD groups are mapped to ArteriQ roles.

### 6.3 Password rules and lockout
Local passwords must have at least 10 characters. After 5 failed attempts the account is locked for 15 minutes (error AQ-602). An administrator can unlock it earlier in Settings > Users > Unlock.

### 6.4 Forgotten password
Local accounts: an administrator resets the password in Settings > Users > Reset password. The user must set a new password at the next sign-in. Directory accounts: the password is managed by hospital IT, not by ArteriQ.

### 6.5 Automatic sign-out
By default ArteriQ signs a user out after 20 minutes without activity. An open analysis is saved as a draft before sign-out. The timeout can be changed in Settings > Security (5 to 120 minutes).

## 7. DICOM Configuration

### 7.1 Local settings
In Settings > DICOM > Local node set:
- AE title (default ARTERIQ)
- Listening port (default 11112)
- Maximum concurrent associations (default 4)

After you change the AE title or the port, restart the ArteriQ Node service.

### 7.2 Remote nodes
Add each system that sends or receives images in Settings > DICOM > Remote nodes: name, AE title, IP address or host name, port, and role (Send to, Receive from, Worklist).

NOTE: The angiography system and the PACS must also have ArteriQ configured on their side with the same AE title, IP address and port. Most "images do not arrive" problems are a mismatch between the two sides.

### 7.3 Supported objects
- Receive: X-Ray Angiographic Image Storage (multi-frame), Secondary Capture.
- Send: Secondary Capture Image Storage (result images), Encapsulated PDF Storage (report).
- Query: Modality Worklist (optional).

ArteriQ does not support X-Ray Radiofluoroscopic or CT images. Such series are rejected with error AQ-302.

### 7.4 Verification (C-ECHO)
In Settings > DICOM > Remote nodes, select a node and click Verify. ArteriQ sends a DICOM C-ECHO request.
- "Verification succeeded": the network path and the AE titles are correct.
- "Association rejected" (AQ-104): the remote system does not know ArteriQ's AE title, or the AE title is spelled differently.
- "Connection timed out" (AQ-101): wrong IP address or port, the remote system is off, or a firewall blocks the port.

### 7.5 Auto-send to PACS
When Settings > DICOM > Auto-send is on, ArteriQ sends the report and result images to the default PACS node when a Physician approves the report. Items that fail to send stay in the Send Queue (Tools > Send Queue) and are retried every 5 minutes for 24 hours.

## 8. Daily Workflow

### 8.1 Opening a study
1. Studies received from the angiography system appear in the Study List within about 30 seconds of the last image.
2. Double-click a study to open it. The series thumbnails appear on the left.
3. If a study is missing, check the Receive Log (Tools > Receive Log) and see section 11.1.

### 8.2 Choosing frames
Select the run and the frame to analyze. For QCA, choose an end-diastolic frame where the segment is well filled with contrast and not foreshortened or overlapped. ArteriQ suggests a frame (marked with a star), and the user can choose another.

### 8.3 Calibration
QCA needs a calibration to convert pixels to millimetres.
- Automatic calibration uses the geometry information in the DICOM header (isocenter calibration). It is available only when the angiography system writes this information to the images.
- Catheter calibration: the user marks the catheter tip and enters the catheter size in French. ArteriQ detects the catheter edges.

If the DICOM header has no geometry information and no catheter calibration is done, ArteriQ blocks the measurement and shows AQ-401.

WARNING: A wrong catheter size gives wrong measurements for the whole analysis. Check the catheter size before you accept the calibration.

### 8.4 QCA measurement
1. Click QCA and place a start point and an end point on the vessel segment.
2. ArteriQ detects the vessel contours. Correct the contours with the edit tool if needed.
3. ArteriQ shows minimal lumen diameter, reference diameter, percent diameter stenosis and lesion length.
4. Click Accept to add the result to the report.

If contour detection fails (for example because of overlap or poor contrast), ArteriQ shows AQ-403. Choose another frame or draw the contours manually.

### 8.5 LV analysis
1. Open a ventriculogram run.
2. Mark the end-diastolic and end-systolic frames.
3. Draw or accept the automatic LV contours.
4. ArteriQ calculates the volumes and the ejection fraction.

### 8.6 Reports
1. Click Report. The report uses the template chosen in Settings > Reports.
2. Analysts save the report as Draft. A Physician approves it.
3. On approval, the report is locked and, if Auto-send is on, sent to the PACS.
4. To correct an approved report, create an Amendment. The original stays in the history.

## 9. Maintenance

### 9.1 Image cache
ArteriQ keeps received images in the local cache. When free space on the cache disk falls below 15%, ArteriQ deletes the oldest studies whose reports were already sent to the PACS. Studies with unsent or draft reports are never deleted automatically.

CAUTION: If the cache disk is full and no study can be deleted automatically, the Node service stops accepting new images and shows AQ-901. Free space or send pending reports.

### 9.2 Manual cache cleanup
Settings > Storage > Clean up now. Choose an age (for example older than 30 days). Only studies whose reports are on the PACS can be removed.

### 9.3 Logs
Logs are in C:\ProgramData\ArteriQ\Logs. Each day has a file for the workstation (AQ-Workstation-YYYYMMDD.log) and for the Node service (AQ-Node-YYYYMMDD.log). Logs are kept for 30 days. To send logs to support, use Help > Collect diagnostics, which creates a zip file without patient images.

### 9.4 Database backup
Settings > Storage > Back up database creates a backup file in the chosen folder. Northwind recommends a weekly backup to a network share. A backup is required before every update.

### 9.5 Restarting services
To restart the Node service: Tools > Service control > Restart Node, or Windows Services > ArteriQ Node > Restart. Restarting the Node service interrupts images that are being received. The sender usually resends them automatically, but check the Receive Log afterwards.

## 10. Error Messages and Codes

ArteriQ error codes start with AQ- and a three-digit number. The first digit shows the area: 1 network and DICOM, 2 licensing, 3 image import, 4 analysis, 5 reports and export, 6 access, 9 system.

### 10.1 Network and DICOM (AQ-1xx)
| Code | Message | Likely cause | What to do |
| --- | --- | --- | --- |
| AQ-101 | Connection timed out | Wrong IP or port, remote system off, firewall | Check the remote node settings, ping the host, ask IT to check the firewall |
| AQ-102 | Connection refused | The remote system is reachable but not listening on that port | Check the port number on the remote system |
| AQ-104 | Association rejected | AE title not configured on the remote system, or spelled differently | Compare AE titles on both sides, including upper and lower case |
| AQ-106 | Send failed, will retry | Temporary network or PACS problem | Watch Tools > Send Queue. If it still fails after 1 hour, check the PACS |
| AQ-108 | Worklist query failed | Worklist server unreachable or wrong AE title | Run Verify on the worklist node. Studies can still be analyzed with patient details from the images |

### 10.2 Licensing (AQ-2xx)
| Code | Message | Likely cause | What to do |
| --- | --- | --- | --- |
| AQ-201 | License not found | Not activated, or license file deleted | Activate again (chapter 5) |
| AQ-202 | License expired | Subscription ended | Contact your Northwind account manager. Open analyses can still be saved |
| AQ-203 | Hardware ID mismatch | Hardware changed or license copied from another PC | Request a license transfer (section 5.5) |
| AQ-205 | License service unreachable | No internet or port 443 blocked | Check internet access, or use offline activation |
| AQ-207 | Module not licensed | The module is not part of the license | Contact your account manager to add the module |

### 10.3 Image import (AQ-3xx)
| Code | Message | Likely cause | What to do |
| --- | --- | --- | --- |
| AQ-301 | Image could not be read | Damaged file or unsupported compression | Resend the series from the angiography system or the PACS |
| AQ-302 | Unsupported image type | Not an XA image (for example RF or CT) | Send the XA series instead |
| AQ-304 | Duplicate image received | The same image was sent twice | No action needed, the duplicate is ignored |
| AQ-306 | Patient details do not match worklist | Different patient ID or name in the images and the worklist | Check the patient details before you report. Do not merge studies of different patients |

### 10.4 Analysis (AQ-4xx)
| Code | Message | Likely cause | What to do |
| --- | --- | --- | --- |
| AQ-401 | No calibration available | No geometry data in the images and no catheter calibration | Do a catheter calibration (section 8.3) |
| AQ-403 | Contour detection failed | Overlap, poor contrast or foreshortening | Choose another frame or draw contours manually |
| AQ-405 | Frame rate missing | The run has no frame time information | LV analysis cannot run on this series. Use a run with frame information |

### 10.5 Reports and export (AQ-5xx)
| Code | Message | Likely cause | What to do |
| --- | --- | --- | --- |
| AQ-501 | Report template missing | Template deleted or corrupted | Choose another template in Settings > Reports, or restore the default |
| AQ-503 | PDF creation failed | Disk full or a font missing | Free disk space, then click Regenerate report |
| AQ-505 | Report not accepted by PACS | PACS does not accept Encapsulated PDF | Ask the PACS administrator to allow Encapsulated PDF, or switch export to Secondary Capture only |

### 10.6 Access (AQ-6xx)
| Code | Message | Likely cause | What to do |
| --- | --- | --- | --- |
| AQ-601 | Wrong user name or password | Typing error, or Caps Lock on | Try again. After 5 attempts the account locks |
| AQ-602 | Account locked | 5 failed sign-in attempts | Wait 15 minutes or ask an administrator to unlock |
| AQ-604 | Directory sign-in unavailable | Domain controller unreachable | Use a local emergency account (section 11.6) and contact hospital IT |
| AQ-606 | Insufficient permissions | The role does not allow this action | Ask an administrator to change the role |

### 10.7 System (AQ-9xx)
| Code | Message | Likely cause | What to do |
| --- | --- | --- | --- |
| AQ-901 | Cache disk full | No free space and nothing can be deleted | Free space or send pending reports (section 9.1) |
| AQ-903 | Node service not running | Service stopped or crashed | Restart the service (section 9.5). If it stops again, collect diagnostics and contact support |
| AQ-905 | File locked | Antivirus scanning the cache or database | Add the exclusions from section 3.2 |
| AQ-907 | Database migration incomplete | Update interrupted | Do not use the system. Contact support with the update log |
| AQ-909 | Graphics driver not supported | Old or generic graphics driver | Install the graphics vendor's current driver |

## 11. Troubleshooting

### 11.1 Images from the angiography system do not appear
1. Check the Receive Log (Tools > Receive Log). If the images are listed with an error, see the error code in chapter 10.
2. If nothing is listed, the images did not reach ArteriQ. Check that the ArteriQ Node service is running (AQ-903).
3. On the angiography system, check that the send job to ArteriQ did not fail, and that ArteriQ's AE title, IP and port are correct there.
4. Ask IT to confirm that TCP 11112 inbound is open on the workstation firewall.
5. As a temporary workaround, query and retrieve the study from the PACS, if the angiography system sent it there.

### 11.2 Reports do not reach the PACS
1. Open Tools > Send Queue and check the status and error code.
2. Run Verify on the PACS node (section 7.4).
3. If the error is AQ-505, the PACS rejects Encapsulated PDF.
4. After fixing the cause, select the items and click Resend.

### 11.3 The workstation is slow
Common causes, from the most to the least frequent:
1. Antivirus scanning the cache folder (section 3.2).
2. Cache disk almost full or on a mechanical disk.
3. Many studies open at the same time. Close studies you are not using.
4. Less memory than recommended (chapter 3).
5. Generic graphics driver (AQ-909).
Collect diagnostics (section 9.3) if the cause is not clear.

### 11.4 The application closes unexpectedly
1. Restart ArteriQ Workstation. A draft of the open analysis is restored automatically if it was saved in the last 2 minutes.
2. If it happens again with the same study, the study may contain a damaged image (AQ-301). Try another study.
3. Collect diagnostics right after the crash and send them to support with the time of the crash.

### 11.5 The workstation freezes during a live procedure
WARNING: Patient care comes first. Continue the procedure with the angiography system's own measurement tools.
1. Do not restart the PC while images are being sent, if you can avoid it.
2. If ArteriQ does not respond for more than 2 minutes, close it with Task Manager and start it again.
3. Call Northwind support on the urgent line and say that a procedure is in progress (section 12.2).

### 11.6 Nobody can sign in
If Directory sign-in fails for everyone (AQ-604), use the local emergency account created during installation. Its password is kept by the hospital IT department. Report the use of the emergency account to IT afterwards.

### 11.7 License error after a hardware repair
Hardware replacements change the hardware ID and cause AQ-203. Request a license transfer (section 5.5). Northwind can issue a temporary 7-day license so the cath lab can keep working.

### 11.8 Measurements look wrong
1. Check the calibration and the catheter size (section 8.3).
2. Check that the frame is end-diastolic and the segment is not foreshortened.
3. Check the detected contours and correct them.
Support can help with how the software works. Questions about what a measurement means for a patient are clinical questions for the physician.

## 12. Contacting Support

### 12.1 Before you contact support
Have this information ready:
- Site name and the workstation's serial number (Help > About).
- ArteriQ version and build.
- The exact error code and message, and when it happened.
- What the user was doing, and whether a procedure was in progress.
- A diagnostics zip file (Help > Collect diagnostics).

Never send patient names, IDs or images to support by e-mail. Diagnostics files are created without patient data.

### 12.2 Severity levels
| Level | Definition | Example | Target first response |
| --- | --- | --- | --- |
| Critical | The system is down or unsafe during a live procedure, or measurements may be wrong | Workstation frozen with a patient on the table | 30 minutes, 24/7 |
| High | The system cannot be used, no procedure in progress | Images do not arrive, license expired | 4 hours |
| Medium | A function fails but there is a workaround | Reports must be sent to PACS manually | 1 business day |
| Low | Question or request | How to change a report template | 3 business days |

### 12.3 Contact channels
- Urgent line, 24/7: for Critical issues only.
- Support portal: for High, Medium and Low issues.
- E-mail: for Low issues and license file requests.
(Contact details are fictional and omitted in this project.)

## Appendix A. Glossary
- AE title: Application Entity title, the name of a DICOM system on the network.
- C-ECHO: a DICOM test message that checks the connection between two systems.
- C-STORE: the DICOM message used to send images.
- PACS: Picture Archiving and Communication System, the hospital image archive.
- QCA: Quantitative Coronary Angiography.
- XA: X-Ray Angiography, the DICOM modality of cath lab images.
- Worklist: a list of scheduled procedures with patient details, from the hospital information system.
