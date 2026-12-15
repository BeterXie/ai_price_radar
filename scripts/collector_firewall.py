"""Apply only the dedicated collection bridge's egress and host-access rules."""
import subprocess
import json
import argparse
import ipaddress
import os
import re

BRIDGE = 'br-pm-collect'
# OCI maps the public address outside the host: a public-IP hairpin does not
# traverse INPUT with the Docker bridge as ingress. Block it before that NAT.
HOST_ENDPOINTS = ['129.146.71.73/32', '120.26.109.131/32']
PRIVATE = ['0.0.0.0/8','10.0.0.0/8','100.64.0.0/10','127.0.0.0/8','169.254.0.0/16',
           '172.16.0.0/12','192.168.0.0/16','198.18.0.0/15','224.0.0.0/4','240.0.0.0/4','168.63.129.16/32']


def host_endpoints():
    """Include the current node's public NAT address on additional cloud hosts."""
    address = os.environ.get('COLLECTOR_NODE_IPV4')
    if address is None:
        return HOST_ENDPOINTS
    ip = ipaddress.IPv4Address(address)
    if not ip.is_global or ip.is_multicast:
        raise ValueError('COLLECTOR_NODE_IPV4 must be a public IPv4 address')
    return HOST_ENDPOINTS + [str(ip) + '/32']


def apply(binary, chains, jumps):
    # iptables-restore commits the complete table transaction at once; old
    # rules remain enforced if validation fails. Never flush shared chains.
    lines=['*filter']
    for name,rules in chains.items():
        lines += [':'+name+' - [0:0]', '-F '+name]
        lines += ['-A '+name+' '+rule for rule in rules]
    for parent,name in jumps:
        # -C errors when the jump target does not yet exist on first install.
        existing = subprocess.check_output([binary,'-w','-S',parent], universal_newlines=True).splitlines()
        rule = parent+' -i '+BRIDGE+' -j '+name
        for existing_rule in existing:
            if existing_rule == '-A '+rule:
                lines.append('-D '+rule)
        lines.append('-I '+parent+' 1 -i '+BRIDGE+' -j '+name)
    lines.append('COMMIT')
    content='\n'.join(lines)+'\n'
    for args in ([binary+'-restore','--noflush','--test'],[binary+'-restore','--noflush','--wait','5']):
        subprocess.run(args,input=content,universal_newlines=True,check=True)


def ldxp_proxy_rules(path):
    """Allow only the listed public HTTP proxy endpoints."""
    if not path:
        return []
    rules = []
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            match = re.match(r'^(?:http://)?(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})/?$', line)
            address = ipaddress.IPv4Address(match.group(1)) if match else None
            port = int(match.group(2)) if match else 0
            if address is None or not address.is_global or not 0 < port < 65536 or any(
                    address in ipaddress.ip_network(cidr) for cidr in host_endpoints()):
                raise RuntimeError('invalid proxy entry')
            rule = '-d {}/32 -p tcp --dport {} -j RETURN'.format(address, port)
            if rule not in rules:
                rules.append(rule)
    if not rules:
        raise RuntimeError('proxy file has no endpoints')
    return rules


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--enable-16688-proxy', action='store_true')
    parser.add_argument('--ldxp-proxy-file', default='')
    parser.add_argument('--http-proxy-file', default='')
    args = parser.parse_args(argv)
    proxy_pool_rules = []
    for path in (args.ldxp_proxy_file, args.http_proxy_file):
        for rule in ldxp_proxy_rules(path):
            if rule not in proxy_pool_rules:
                proxy_pool_rules.append(rule)
    network = json.loads(subprocess.check_output(['docker','network','inspect','pricememo_collection'], universal_newlines=True))[0]
    networks = network['IPAM']['Config']
    if network['Driver'] != 'bridge' or network['Options'].get('com.docker.network.bridge.name') != BRIDGE or network.get('EnableIPv6') or len(networks) != 1 or networks[0].get('Subnet') != '172.30.93.0/24' or networks[0].get('Gateway') != '172.30.93.1':
        raise RuntimeError('collector network does not match the isolated bridge policy')
    proxy_access = [
        '-s 172.30.93.10 -d 172.30.93.0/24 -p tcp --sport 7891 -m conntrack --ctstate ESTABLISHED -j ACCEPT',
        '-d 172.30.93.10 -p tcp --dport 7891 -j ACCEPT',
    ] if args.enable_16688_proxy else []
    gateway = ['! -s 172.30.93.10 -d 172.30.93.1 -p tcp --dport 18081 -j ACCEPT'] if args.enable_16688_proxy else ['-d 172.30.93.1 -p tcp --dport 18081 -j ACCEPT']
    proxy_egress = ['-s 172.30.93.10 -p tcp -j RETURN'] if args.enable_16688_proxy else []
    apply('iptables', {
        'PMCOLLECT_INPUT':gateway+['-j REJECT'],
        'PMCOLLECT_EGRESS':gateway+proxy_access+['-d '+cidr+' -j REJECT' for cidr in PRIVATE + host_endpoints()]+proxy_egress+proxy_pool_rules+[
            '-p tcp -m multiport --dports 53,80,443 -j RETURN', '-p udp --dport 53 -j RETURN', '-j REJECT'],
    }, [('INPUT','PMCOLLECT_INPUT'),('DOCKER-USER','PMCOLLECT_EGRESS')])
    apply('ip6tables', {'PMCOLLECT6_DENY':['-j REJECT']}, [('INPUT','PMCOLLECT6_DENY'),('FORWARD','PMCOLLECT6_DENY')])
    print('Collection bridge policy applied')


if __name__ == '__main__':
    main()
