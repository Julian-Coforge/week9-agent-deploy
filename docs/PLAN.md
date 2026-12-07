# Week 9 Plan: Deploy an Agent to AWS and a Simulated On-Prem Environment

## Agent selection

<!-- Which Week 8 agent, whose pipeline, and why. -->

## Scope

## AWS deployment

### Architecture

### IAM

### Networking

### Build, push and deploy

## On-prem deployment (Ollama)

### Architecture

### Code changes

### Air-gap considerations

## Test input

<!-- Shared input in docs/test_input.json, used for both deployments. -->

## Testing approach

## Comparison and recommendation

## Open questions

## Milestones

---

## Rubric checklist (100 pts)

- [ ] **IAM role scoped to least privilege**, with a justification for each permission (20)
- [ ] **AWS deployment via ECR + ECS/Fargate** runs under that IAM role (15)
- [ ] **Networking is deliberate and documented**: subnet choice and security group rules (15)
- [ ] **Ollama on-prem deployment** runs and produces reasonable output (15)
- [ ] **Docs explain the architectural differences** between the two deployments, air-gap considerations, and why clients need on-prem (15)
- [ ] **Comparison of cost, complexity and output quality**, with a recommendation for a strict data-residency client vs one without (10)
- [ ] **Both deployments confirmed on the same test input** (10)

## Deliverable checklist

Single PDF, screenshots in this order:

- [ ] 1. IAM role and policy
- [ ] 2. Terminal output of build, push and deploy to ECS/Fargate
- [ ] 3. AWS run output for the test input
- [ ] 4. Networking config (subnets, security groups)
- [ ] 5. Ollama setup and the modified agent code calling it
  - [x] Ollama + `llama3.2:3b` installed and verified
  - [ ] Modified agent code calling Ollama
- [ ] 6. On-prem run output for the same test input
- [ ] 7. Full deployment, networking and access-control doc
- [ ] 8. Comparison and recommendation
