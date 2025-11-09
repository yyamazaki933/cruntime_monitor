#!/usr/bin/env python3

# ROS Runtime Monitor for CLI
# 2025.11 yudai.yamazaki

import os, sys, tty, termios
from datetime import datetime
from argparse import ArgumentParser

import rospy
from diagnostic_updater import DiagnosticArray, DiagnosticStatus
from natsort import natsorted


# status.level
OK    = DiagnosticStatus.OK
WARN  = DiagnosticStatus.WARN
ERROR = DiagnosticStatus.ERROR
STALE = DiagnosticStatus.STALE

# display modes
LIST = 0
NODE = 1
DIAG = 2

# sort modes
LEVEL = 0
NAME  = 1

# text color syntax
R = '\033[31m'
G = '\033[32m'
B = '\033[34m'
Y = '\033[33m'
N = '\033[0m'

# config
CHECK_INTERVAL = 0.5  # sec
STALE_TIME = 10       # sec

FD = sys.stdin.fileno()
INIT_ATTR = termios.tcgetattr(FD)


def getch():
    tty.setcbreak(FD)
    c = sys.stdin.read(1)
    termios.tcsetattr(FD, termios.TCSAFLUSH, INIT_ATTR)
    return c


def getLevelText(level):
    if level == OK:
        return f"{G}[OK]   {N}"
    elif level == WARN:
        return f"{Y}[WARN] {N}"
    elif level == ERROR:
        return f"{R}[ERROR]{N}"
    else:
        return f"{R}[STALE]{N}"


class Status:
    def __init__(self, status, node_id, diag_id, header) -> None:
        self.name = status.name
        self.node_name = f"/{status.name.split(':')[0].strip()}"
        self.diag_name = status.name.split(':')[1].strip()
        self.level = status.level
        self.message = status.message
        self.values = status.values
        self.nid = node_id
        self.did = diag_id
        self.stamp = header.stamp.secs
        self.seq = header.seq
        self.prev_stamp = 0
        self.timeout = 0
    
    def update(self, status, header):
        self.level = status.level
        self.message = status.message
        self.values = status.values
        self.stamp = header.stamp.secs
        self.seq = header.seq
        self.timeout = 0

    def ping(self):
        if self.stamp == self.prev_stamp:
            self.timeout += CHECK_INTERVAL
        if self.timeout > STALE_TIME:
            self.level = STALE
        self.prev_stamp = self.stamp


class CRuntimeMonitor:
    def __init__(self) -> None:
        dt = datetime.now()
        rospy.init_node(f'cruntime_monitor_{dt:%Y%m%d%H%M%S}')

        parser = ArgumentParser(description="")
        parser.add_argument("-t", "--topic", default="/diagnostics", help="Target diag topic")
        args = parser.parse_args()

        self.topic = args.topic
        self.node = 0
        self.diag = 0
        self.nodelist = {}
        self.diaglist = {}
        self.mode = LIST
        self.sort = LEVEL
        self.verbose = False
        self.select = False
        self.keybuff = ''
        self.current_stamp = 0

        os.system('clear')

        rospy.Subscriber(self.topic, DiagnosticArray, self.diagCallback)
        rospy.Timer(rospy.Duration(CHECK_INTERVAL), self.timer1Callback) # type: ignore
        rospy.Timer(rospy.Duration(0.1), self.timer2Callback) # type: ignore
        rospy.spin()


    def diagCallback(self, msg:DiagnosticArray):
        self.current_stamp = msg.header.stamp.to_sec()

        nid = len(self.nodelist)
        did = len(self.diaglist)

        for state in msg.status: # type: ignore
            if state.name not in self.diaglist:
                status = Status(state, nid, did, msg.header)
                self.diaglist[state.name] = status
                did += 1
                if status.node_name not in self.nodelist:
                    self.nodelist[status.node_name] = nid
            else:
                status = self.diaglist[state.name]
                status.update(state, msg.header)


    def timer1Callback(self, e):
        self.checkDiagList()
        if self.mode == LIST:
            self.printDiagList()
        if self.select:
            print("select >", self.keybuff)


    def checkDiagList(self):
        if len(self.diaglist) == 0:
            print(f"Waiting diag message...")
            return

        node_status = []
        for status in self.diaglist.values():
            status.ping()

            if self.mode == DIAG and status.did == self.diag:
                self.printSingleStatus(status)
            elif self.mode == NODE and status.nid == self.node:
                node_status.append(status)

        if node_status:
            self.printNodeStatus(node_status)


    def printDiagList(self):
        if len(self.diaglist) == 0:
            return

        if self.sort == LEVEL:
            sort_diaglist = natsorted(self.diaglist.items(), key=lambda x:x[1].level, reverse=True)
        else:
            sort_diaglist = natsorted(self.diaglist.items(), key=lambda x:x[1].node_name)

        os.system('clear')
        dt = datetime.fromtimestamp(self.current_stamp)
        print("---------------------------------------------------------------")
        print(f" topic : {self.topic}")
        print(f" stamp : {self.current_stamp:<20} ({dt:%Y/%m/%d %H:%M:%S})")
        print("---------------------------------------------------------------")

        namelen = 0
        for _, status in sort_diaglist:
            nlen = len(status.node_name)
            if nlen > namelen:
                namelen = nlen

        print(f" NID  LEVEL   NODE_NAME : DIAG_NAME")
        for _, status in sort_diaglist:
            status:Status
            level = getLevelText(status.level)
            text = f" {status.nid:<4} {level} {status.node_name:<{namelen}} : {status.diag_name}"
            print(text)
        print("---------------------------------------------------------------")
        print("[l] Sort by level, [n] Sort by nodename, [<NID>] Show specific node")


    def printNodeStatus(self, statuslist):
        os.system('clear')
        show_header = True
        for status in statuslist:
            self.printSingleStatus(status, show_header=show_header, show_single=False)
            show_header = False
        print("---------------------------------------------------------------")
        print("[q] Go back list, [v] Show/Hide verbose info, [<DID>] Show specific status")


    def printSingleStatus(self, status:Status, show_header:bool=True, show_single:bool=True):
        if show_single:
            os.system('clear')
        if show_header:
            dt = datetime.fromtimestamp(status.stamp)
            print("---------------------------------------------------------------")
            print(f" node  : {status.node_name}")
            print(f" stamp : {status.stamp}  ({dt:%Y/%m/%d %H:%M:%S})")
            print(f" seq   : {status.seq}")
            print("---------------------------------------------------------------")
            print(f" DID  LEVEL   NAME : MESSAGE")
            
        if self.verbose:
            print("---------------------------------------------------------------")

        level = getLevelText(status.level)
        text = f" {status.did:<4} {level} {status.diag_name} : {status.message}"
        print(text)

        if status.values and self.verbose:
            print("")
            keylen = 0
            vallen = 0
            for item in status.values:
                klen = len(item.key)
                vlen = len(item.value)
                if klen > keylen:
                    keylen = klen
                if vlen > vallen:
                    vallen = vlen
            for item in status.values:
                print(f"   [ {item.key:<{keylen}} | {item.value:<{vallen}} ]")
            print("")

        if show_single:
            print("---------------------------------------------------------------")
            print("[q] Go back list, [v] Show/Hide verbose info")


    def timer2Callback(self, e):
        key = getch()
        
        if not self.select and key == "s":
            self.select = True
            return
        elif self.select and key == '\n':
            self.select = False
            key = self.keybuff
            self.keybuff = ''
            try:
                num = int(key)
            except:
                return
            if self.mode == LIST:
                self.openStatus(node_id=num)
            elif self.mode == NODE:
                self.openStatus(diag_id=num)
            return

        if self.select:
            self.keybuff += key
            return

        if self.mode == LIST:
            if key == "l":
                self.sort = LEVEL
                print(f"sort: LEVEL")
                self.printDiagList()
            elif key == "n":
                self.sort = NAME
                print(f"sort: NAME")
                self.printDiagList()
            return

        if self.mode == NODE or self.mode == DIAG:
            if key == "v":
                self.verbose = not self.verbose
                print(f"vervose: {self.verbose}")
                return

        if self.mode == NODE:
            if key == "q":
                self.mode = LIST
                print(f"mode: LIST")
                self.printDiagList()
            return

        if self.mode == DIAG:
            if key == "q":
                self.verbose = False
                self.mode = NODE
                print(f"mode: NODE")
            return


    def openStatus(self, node_id=None, diag_id=None):
        if node_id is not None:
            for nid in self.nodelist.values():
                if node_id != nid:
                    continue
                self.node = nid
                self.verbose = False
                self.mode = NODE
                print(f"mode: NODE")
                return
            print("Error: NID not found!")

        elif diag_id is not None:
            for status in self.diaglist.values():
                status:Status
                if diag_id != status.did:
                    continue
                self.diag = status.did
                self.verbose = True
                self.mode = DIAG
                print(f"mode: DIAG")
                self.printSingleStatus(status)
                return
            print("Error: DID not found!")


if __name__ == '__main__':
    CRuntimeMonitor()
    termios.tcsetattr(FD, termios.TCSAFLUSH, INIT_ATTR)
