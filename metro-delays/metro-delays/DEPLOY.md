# Put the tracker online

These steps use Amazon Lightsail. The setup script works on any Ubuntu 24.04 server.

## 1. Put the code on GitHub

1. In VS Code, choose **File > Open Folder** and open the folder that contains `README.md`.
2. Open **Source Control** in the left bar and choose **Publish to GitHub**, then the **public** option.
3. On GitHub, check that you do **not** see `.env` or any `.db` file. Git ignores both.

If `.env` ever does get uploaded, replace your key at developer.wmata.com. Deleting the file is not enough, because GitHub keeps old versions.

## 2. Create the server

1. In the Lightsail console, choose **Create instance**.
2. Pick **Linux/Unix**, then **OS Only**, then **Ubuntu 24.04 LTS**.
3. Pick the plan with **1 GB of memory** and a public IPv4 address. Check the price and free trial shown there.
4. When it is running, open its **Networking** tab and attach a **static IP**, so the address does not change.

## 3. Install

Choose **Connect using SSH** to open a terminal in your browser. Replace the address below with your repository's, then run both lines:

```
sudo git clone https://github.com/YOUR-NAME/YOUR-REPO.git /opt/metro-delays
sudo bash /opt/metro-delays/deploy/setup.sh
```

Paste your WMATA key when it asks. Then open `http://YOUR-STATIC-IP` in a browser, using `http`, not `https`.

## Later

| Task | Command on the server |
|---|---|
| See if it is running | `systemctl status metro-delays` |
| See recent errors | `journalctl -u metro-delays -n 50` |
| Enter a different WMATA key | `sudo rm /etc/metro-delays.env`, then run the setup script again |
| Install changes you pushed to GitHub | `sudo git -C /opt/metro-delays pull && sudo bash /opt/metro-delays/deploy/setup.sh` |
| Use your own domain with https | Point the domain at the static IP, open port 443 in the Networking tab, then `sudo bash /opt/metro-delays/deploy/setup.sh yourdomain.com` |

A stopped Lightsail server still costs money. To end the charges, delete the server and its static IP. Deleting the server also deletes the data it collected.
