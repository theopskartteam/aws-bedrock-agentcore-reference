# Set up the application on EC2 (Amazon Linux 2023)

You will run the NovaBank web app and API on one EC2 instance, plus WireMock, which plays the outside systems (credit bureau, document service, fraud vendor). At first the agents run inside the app, so you have a working product before touching AgentCore. Guide 04 moves the agents to AgentCore.

Region used everywhere: **us-east-1**. Replace `<ACCOUNT_ID>` and `<REGION>` in the policy files under `ops/iam/` before you paste them.

## 1. Create the instance role (IAM)

1. IAM, **Roles**, **Create role**, trusted entity **AWS service**, use case **EC2**.
2. Attach the AWS managed policy **AmazonSSMManagedInstanceCore**. This lets you open a shell without SSH.
3. Name it `novabank-app-role`, create it.
4. Open the role, **Add permissions**, **Create inline policy**, JSON tab, paste `ops/iam/app-ec2-policy.json`, name it `novabank-app`.

Look at what the policy allows: invoke agents, use memory, publish metrics to the `NovaBank` namespace, read and write the live switches, and publish customer notices to the SNS topic `novabank-customer-notices` (guide 04, step 12). Nothing else. Type your 12-digit account ID for `<ACCOUNT_ID>`, `us-east-1` for `<REGION>`, and `novabank-code-<your account ID>` for `<CODE_BUCKET>`. That is the name of the bucket you create in guide 04, step 3; the policy may name a bucket that does not exist yet. (It lets the instance read its own releases from `app/`, which the pipeline in guide 10 uses.) The file also holds a statement that reads the Gateway secret, which only the check scripts in guide 04 need.

## 2. Launch the instance (EC2)

| Setting | Value |
|---|---|
| Name tag | `novabank-app` (the heartbeat alarm and your runbooks refer to it) |
| AMI | Amazon Linux 2023 |
| Instance type | `t3.small` |
| Key pair | None needed, you will use Session Manager |
| Network | Default VPC, public subnet, auto-assign public IP |
| Security group | Inbound **TCP 8000 from My IP only**. No SSH |
| Storage | 20 GiB gp3 |
| Advanced, IAM instance profile | `novabank-app-role` |

## 3. Open a shell

EC2, select the instance, **Connect**, **Session Manager**, **Connect**. If the button is disabled wait two minutes after launch and check that the role is attached.

Everything below runs in that shell.

## 4. Install Python and Git

Amazon Linux 2023 ships Python 3.9 as the system Python. Python 3.12 installs next to it.

```bash
sudo dnf install -y python3.12 python3.12-pip git
python3.12 --version
```

## 5. Get the code

```bash
cd /home/ec2-user
git clone <YOUR_REPO_URL> novabank
cd novabank
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-backend.txt
```

If the session opened as `ssm-user`, run `sudo su - ec2-user` first so files belong to `ec2-user`.

## 6. First run

```bash
HOST=0.0.0.0 NOVABANK_DB=/tmp/novabank.db python -m novabank.backend.app
```

From your laptop open `http://<instance public IP>:8000`. There are three screens, picked in the **Signed in as** box:

| Who | Pick | What you see |
|---|---|---|
| Customer | Maya Chen (C-1001), or another customer | A chat and **My applications**. The customer sees only a plain status and a fixed message, never agent details |
| Underwriter | Dana Whitfield (U-2001) | The queue, each application with the agents' results and a draft letter, and the buttons **Approve**, **Return for more info**, **Reject** |
| Operator | Sam Rivera (O-3001) | Live switches, all applications, the flow board replay and numbers |

As Maya, click **Clean vehicle loan**. Then switch to the underwriter, open the application and decide. Switch back to Maya: the outcome and the underwriter's note are now in **My applications**. Stop the app with Ctrl+C.

At this point the product works, with a scripted model and the agents inside the app. Nothing has touched AWS AI services yet.

## 7. Run it as a service

```bash
echo $VIRTUAL_ENV                       # just to see where your current venv lives
deactivate
cd ~/aws-bedrock-agentcore-reference
ls requirements-backend.txt             # must exist
python3.12 --version || python3 --version
python3.12 -m venv .venv                # use python3 if the line above says python3.12 is missing
.venv/bin/pip install -r requirements-backend.txt
ls -l ~/novabank/.venv/bin/python       # must show a file now
sudo systemctl restart novabank
sudo systemctl status novabank --no-pager
curl -s localhost:8000/api/health
```


Useful commands you will use in the videos:

```bash
journalctl -u novabank -f          # live logs, one JSON line per event
sudo systemctl restart novabank
```

The service restarts itself if it crashes.

## 8. Run the outside systems (WireMock in Docker)

NovaBank's credit bureau, document service and fraud screening vendor are other companies' systems. In this project they are **WireMock**, a fake web service that answers with fixed mock data. It runs in a container on this same instance.

```bash
sudo dnf install -y docker
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
```

The new group only applies to a new login. Close the Session Manager window, open a new one, run `sudo su - ec2-user`, then **check it worked**:

```bash
docker ps
```

It must print a (possibly empty) table. If it says `permission denied ... docker.sock`, run `newgrp docker` and try `docker ps` again. Then:

```bash
cd novabank && ./scripts/run-wiremock.sh
sleep 15
curl -s localhost:8080/credit-bureau/v1/profiles/C-1001
curl -s -o /dev/null -w "%{http_code}\n" localhost:8080/credit-bureau/v1/profiles/C-9999
curl -s localhost:8080/__admin/mappings | head -30
```

The first call returns Maya Chen's mock credit profile. The second returns `404`, an unknown customer. The third lists every stub WireMock knows. Open one stub file in `wiremock/mappings/` and read it: it is just "when someone asks for this URL, answer with this JSON". The data comes from `data/customers/`. If you change the data, run `python scripts/gen_wiremock.py` and restart WireMock.

Now make the app's agents use it. In `/etc/novabank.env` add the line below, and restart:

```bash
echo 'NOVABANK_EXTERNAL_URL=http://127.0.0.1:8080' | sudo tee -a /etc/novabank.env
sudo systemctl restart novabank
```

Run an application in the browser, then see the calls the agents made to the outside systems:

```bash
docker logs wiremock 2>&1 | tail -5
curl -s localhost:8080/__admin/requests | head -20
```

Write down the instance's **private IP**. You need it in guide 04, step 7:

```bash
hostname -I | awk '{print $1}'
```

Port 8080 stays closed to the internet. Only this instance and, later, the tools Lambda can reach it.

## 9. Point it at the real agents (after guide 04)

Edit `/etc/novabank.env` (for example `sudo vi /etc/novabank.env`). Uncomment `NOVABANK_RUNTIME_ARNS` and `NOVABANK_MEMORY_ID` and fill them in. **The web app needs seven keys**: the six specialists plus `coordinator`. (The coordinator Runtime itself only has six.) The file also holds `AWS_DEFAULT_REGION=us-east-1`, which the AWS libraries need. Add `NOVABANK_CUSTOMER_TOPIC_ARN` when you do guide 04, step 12. Then:

```bash
sudo systemctl restart novabank
```

The backend now calls the coordinator Runtime in AWS. Run one application and look at the flow board: the steps are the same, but each now ran in its own Runtime.

## Notes

- The sign-in is a development login so viewers can switch between customers. Keep port 8000 restricted to your IP. HTTPS, a load balancer and real sign-in (Cognito) are in the paid course.
- The database is a local SQLite file. That is fine for one instance. The paid course moves it to a managed database.
