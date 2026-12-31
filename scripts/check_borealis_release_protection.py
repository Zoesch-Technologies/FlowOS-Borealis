#!/usr/bin/env python3
"""Fail closed before the signing job can see secrets. No secrets are read.
Checks only GitHub's enforcement metadata for the exact approved branch and
environment. The network request credential is read-only GitHub Actions token.
"""
from __future__ import annotations
import json,os,re,sys,urllib.request
from urllib.parse import quote
BRANCH='borealis-release-approved'
ENV='borealis-ota-release'

def validate(ref,branch,env,policies):
    if ref!='refs/heads/'+BRANCH:raise ValueError('Wrong release ref')
    if branch.get('name')!=BRANCH or branch.get('protected') is not True:raise ValueError('Approved release branch is not reported as protected')
    if env.get('name')!=ENV:raise ValueError('Wrong deployment environment')
    p=env.get('deployment_branch_policy') or {}
    if p.get('custom_branch_policies') is not True or p.get('protected_branches') is True:raise ValueError('Exact custom deployment branch restriction required')
    rows=policies.get('branch_policies') or []
    if policies.get('total_count')!=1 or len(rows)!=1 or rows[0].get('name')!=BRANCH or rows[0].get('type')!='branch':raise ValueError('Deployment environment must allow exactly the approved branch, no tags')
    reviewers=[r for r in env.get('protection_rules',[]) if r.get('type')=='required_reviewers' and r.get('reviewers')]
    if not reviewers:raise ValueError('Enforced required deployment reviewer is missing')
    if env.get('can_admins_bypass') is not False:raise ValueError('Administrator bypass must be disabled and explicitly reported')

def main():
    repo=os.environ.get('GITHUB_REPOSITORY','');token=os.environ.get('GH_TOKEN','');ref=os.environ.get('GITHUB_REF','')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/FlowOS-Borealis',repo) or not token:raise ValueError('Missing exact repository identity or read-only job token')
    org,name=repo.split('/');base='https://api.github.com/repos/'+quote(org,safe='')+'/'+quote(name,safe='')
    def get(path):
        req=urllib.request.Request(base+path,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'borealis-release-preflight'})
        with urllib.request.urlopen(req,timeout=30) as response:return json.load(response)
    # Do not access environment secret lists or disclose any credential.
    branch=get('/branches/'+BRANCH);env=get('/environments/'+ENV);policies=get('/environments/'+ENV+'/deployment-branch-policies?per_page=100')
    validate(ref,branch,env,policies)
    print('PASS exact enforced approved branch, deployment branch policy, reviewer gate, and no admin bypass')
if __name__=='__main__':
    try:main()
    except Exception as e:
        # Never echo raw request headers/response body or token.
        print('Protected release preflight refused:',type(e).__name__,str(e) if isinstance(e,ValueError) else 'API metadata unavailable',file=sys.stderr);sys.exit(1)
