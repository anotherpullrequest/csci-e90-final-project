# CSCI E-90 Final Project: Proposal Questions

Proposal due **Tuesday, Dec 1, 11:59 PM ET** (no late days). One page, with the four sections below.

Fill in your answers under each question. Notes and bullets are fine.

---

## 1. Objective

### 1.1 What problem are you trying to solve?
Is it something from work, a personal interest, or a gap you've noticed?

I work a lot with Cloud, AI and Security.  I wanted to look at how I can use AWS AI services to support the following.
- Identify prompt injection
- Enforce policies when using AI agents
- Provide visibility into user acitvity
- Prevent data exfiltration of PII data
- 

> 

### 1.2 What are you building?
Describe it in a sentence or two (an app, a pipeline, infrastructure, an automation, an AI agent, a comparison between cloud providers…).

I have a few items or tiers of the application that I would like to build.

Tier 1 - MVP
1. AWS Agent Core with MCP / agents / Cedar policies
2. UI that provides visiblity into user actions and policy enforcement
   
Tier 2 - Optional if time permits
1. E-Commerce site with chat support
2. 

> 

### 1.3 What will the demo show?
What will viewers see working in the 8+ minute video? For example: "a user uploads X and gets Y," or "I deploy the stack with one command and show Z."

During the demo I will show multiple agents communicating with my e-commerce agent.  It will capture user activity , Policy enforcement, etc.  I will show the users agent prompts from Claude Code communicate with the e-commerce agent.  I will also show the user/agent activity from the AI Governance UI.

I may show off the recommendation agent in Agent Core too but that is a stretch goal

If I implement Tier 2, then I will show activity from e-commerse site rather than Claud Code.

> 

### 1.4 How does it go beyond class work?
Is this a large-scale build of something from class, or a new area the course didn't cover? Which homework does it go beyond, and how?

Not sure if this will be somehting that I would roll out at work since we may be looking at Okta for Agents.  However, the governance, policy, and tracebility will be somthing that I can leverage with alternative solutions.

> 

---

## 2. Technology

### 2.1 Which AWS services will you use?
For example: Lambda, ECS/Fargate, S3, DynamoDB, API Gateway, Bedrock, CloudFront.
- Bedrock Agent Core
- Cognito
- CloudWatch
- ECS/Fargate
- ALB
- Lambda (maybe)
-
- 

> 

### 2.2 Other cloud providers?
Will you use or compare Azure, GCP or anyone else?
- No I will stick with AWS for this implemenation
> 

### 2.3 Tools and languages
Which languages, frameworks and infrastructure-as-code tools (Terraform, CDK, CloudFormation)?

- IaC - TBD - either Terraform , AWS CDK / CloudFormation
- MCP Python (FastMCP)
- FrontEnd Python FastAPI
- Lambda (Python Boto)
- 


> 

---

## 3. Architecture

### 3.1 Data flow
Walk through it from start to finish. Who or what triggers it, where does the data go, and what comes out at the end?


> 

### 3.2 Known components
Are there any parts you already know about, such as auth, a frontend, queues, scheduled jobs or monitoring?

> 

---

## 4. Project Benefits

### 4.1 Why does it interest you?

> 

### 4.2 How is it useful to you now or later?
At work, in an interview, or in your career.

> 
