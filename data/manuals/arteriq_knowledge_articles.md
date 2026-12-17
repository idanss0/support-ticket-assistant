# ArteriQ Workstation 4.2 - Knowledge Articles

FICTIONAL PRODUCT. ArteriQ Workstation and Northwind Cardio Imaging are invented for a student project (AI developers course, Hebrew University, 2026). These articles describe no real product, and they must not be used for any clinical purpose.

Document number: NCI-AQ-KA-4.2-EN, revision A, December 2026. Short answers to questions that Northwind support receives often. Each article points to the full instructions in the User and Service Guide (UG) or the IT and Network Deployment Guide (IT).

## 1. Licensing

### 1.1 How do I check which modules are licensed and when the license expires?
Open Help > License. The window shows the license type (node-locked, floating or trial), the licensed modules, the expiry date of each module and the workstation's hardware ID. A module that is not licensed is greyed out in the menu (UG 5.1).
After a renewal, click Refresh in the same window to download the new expiry date. If the yellow expiry banner stays after the refresh, see known issue KI-4204 in the Release Notes 4.2.
Give the hardware ID shown here when you ask Northwind for a license transfer.

### 1.2 How do I move ArteriQ to a new PC?
Plan the move for a day without procedures. The image cache is not moved: studies whose reports are on the PACS can be retrieved from the PACS later.
1. On the old PC, make sure the Send Queue is empty (Tools > Send Queue), so that no report is lost.
2. Back up the database (Settings > Storage > Back up database) and export the settings (Settings > General > Export settings). Copy both files to the network share.
3. On the old PC, deactivate the license (Help > License > Deactivate).
4. Install the same ArteriQ version on the new PC (UG 4.2).
5. On the new PC, restore the database (Settings > Storage > Restore database) and import the settings (Settings > General > Import settings).
6. Activate the license on the new PC (UG 5.2 or 5.3).
7. If the new PC has a different IP address, update ArteriQ's entry on every angiography system and on the PACS, and update the firewall rules (IT 3.1).
8. Run Verify on every remote node and send one test study.
If the old PC does not start at all, skip steps 1 to 3 and contact support with the old and the new hardware IDs (UG 5.5).

## 2. DICOM and Images

### 2.1 How do I connect a new angiography room?
Both sides must know each other. Most failures come from setting up only one side.
1. In ArteriQ, add the new system in Settings > DICOM > Remote nodes with its AE title, IP address, port and the role Receive from.
2. On the new angiography system, the vendor's engineer adds ArteriQ as a destination with ArteriQ's AE title, IP address and listening port (Settings > DICOM > Local node).
3. If the workstation firewall rule is limited to known IP addresses, ask IT to add the new system's address (IT 3.1).
4. Ask the engineer to run the DICOM echo test from the angiography system to ArteriQ. Verify in ArteriQ tests only the opposite direction (IT 3.2).
5. Send a short test run and check that it appears in the Study List and in Tools > Receive Log.

### 2.2 How do I get an older study back from the PACS?
ArteriQ removes old studies from its local cache automatically once their reports are on the PACS (UG 9.1). The images are still on the PACS.
1. In the Study List, click Query PACS.
2. Search by patient ID, accession number or study date.
3. Select the study and click Retrieve. The study appears in the Study List when the last image arrives.
Retrieve needs the PACS to have ArteriQ configured as a move destination (the same AE title, IP address and port as for sending). If Retrieve fails while Verify succeeds, ask the PACS administrator to add ArteriQ as a move destination.

## 3. Users and Sign-in

### 3.1 What changes when we switch from local accounts to Directory sign-in?
- Users sign in with their hospital user name and password. Password resets and lockouts are handled by hospital IT, not in ArteriQ (UG 6.4).
- Roles come from AD groups (IT 6.3). Changing a user's role means changing their AD group membership. The change applies at the next sign-in.
- Existing local accounts keep working. Northwind recommends disabling local accounts that are no longer needed, but keeping one local Administrator and the local emergency account (UG 11.6).
- Reports and drafts created under a local account stay linked to that account. They are not moved to the user's directory account.

## 4. Reports

### 4.1 How do I add a field to the report template?
Only an Administrator can change templates.
1. Open Settings > Reports, select the template and click Edit. The Report Designer opens.
2. Drag a field from the Fields list to the place you want in the template. Fields filled from the images (for example Performing physician, Study date, Referring physician) take their values from the DICOM header sent by the angiography system.
3. Click Preview to check the layout with the last approved report, then Save.
A changed template applies only to new reports. Approved reports keep the template they were approved with. If a field filled from the images is empty in the report, the angiography system did not send that value: check the field on the angiography system's patient registration screen.

## 5. Diagnostics and Logs

### 5.1 How do I collect diagnostics when ArteriQ does not start?
Help > Collect diagnostics needs the application to be running. When it does not start, use the Windows Start menu: ArteriQ > Collect diagnostics. The shortcut runs the same tool without opening the application and saves the zip file to the desktop. The zip file contains logs and settings, without patient images (UG 9.3).
Send the zip file through the support portal, together with the exact error message and the time it appeared.

### 5.2 What happens to reports that stay in the Send Queue?
Items that fail to send are retried every 5 minutes for 24 hours (UG 7.5). After 24 hours the item stays in Tools > Send Queue with the status Failed. It is not deleted and is not retried again.
1. Fix the cause (see UG 11.2).
2. Select the failed items and click Resend.
An Administrator can remove an item from the queue with Remove, for example a duplicate report. A removed item is not sent, so check first that the report is on the PACS.

## 6. Training

### 6.1 How can new staff practise without patient studies?
The installation media includes a set of anonymized training studies. An Administrator imports them in Settings > General > Training studies > Import. Training studies are marked TRAINING in the Study List, and reports created from them are never sent to the PACS.
Remove the training studies when they are no longer needed (Settings > General > Training studies > Remove).
