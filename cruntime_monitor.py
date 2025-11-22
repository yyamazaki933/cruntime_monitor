#!/usr/bin/env python3

# ROS Runtime Monitor for CLI
# 2025.11 yudai.yamazaki

import os, sys, tty, termios, re
from datetime import datetime
from argparse import ArgumentParser

from natsort import natsort_keygen, natsorted
import rospy
from diagnostic_updater import DiagnosticArray, DiagnosticStatus


# status.level
OK    = DiagnosticStatus.OK
WARN  = DiagnosticStatus.WARN
ERROR = DiagnosticStatus.ERROR
STALE = DiagnosticStatus.STALE

# key modes
OFF = 0
ESC = 1
SELECT = 2
GREP = 3

# text color syntax
R = '\033[1;31m'
G = '\033[1;32m'
B = '\033[1;34m'
Y = '\033[1;33m'
A = '\033[2;37m'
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
        return f'{G}[OK]   {N}'
    elif level == WARN:
        return f'{Y}[WARN] {N}'
    elif level == ERROR:
        return f'{R}[ERROR]{N}'
    else:
        return f'{A}[STALE]{N}'


def check_roscore():
    import rosgraph, socket
    try:
        rosgraph.Master('/rostopic').getPid()
    except socket.error:
        print('Error: Unable to communicate with master!')
        exit(1)


class Status:
    def __init__(self, status, header) -> None:
        self.name = '/' + status.name
        self.node_name = f'{status.name.split(":")[0].strip()}'
        self.diag_name = status.name.split(':')[1].strip()
        self.level = status.level
        self.message = status.message
        self.values = status.values
        self.stamp = header.stamp.to_sec()
        self.prev_stamp = 0
        self.timeout = 0
    
    def update(self, status, header):
        self.level = status.level
        self.message = status.message
        self.values = status.values
        self.stamp = header.stamp.to_sec()
        self.timeout = 0

    def ping(self):
        if self.stamp == self.prev_stamp:
            self.timeout += CHECK_INTERVAL
        if self.timeout > STALE_TIME:
            self.level = STALE
        self.prev_stamp = self.stamp


class CRuntimeMonitor:
    def __init__(self) -> None:
        parser = ArgumentParser(description='ROS Runtime Monitor for CLI')
        parser.add_argument('-t', '--topic', default='/diagnostics', help='Target diagnostics topic')
        args = parser.parse_args()

        check_roscore()

        dt = datetime.now()
        rospy.init_node(f'cruntime_monitor_{dt:%Y%m%d%H%M%S}')

        self.topic = args.topic
        self.diaglist = {}
        self.verbose = False
        self.keymode = OFF
        self.grep = ''
        self.conts_offset = 0
        self.keybuff = ''
        self.user_msg = ''
        self.current_stamp = 0

        tsize = os.get_terminal_size()
        self.rows = tsize.lines
        self.columns = tsize.columns

        os.system('clear')

        rospy.Subscriber(self.topic, DiagnosticArray, self.diagCallback)
        rospy.Timer(rospy.Duration(CHECK_INTERVAL), self.timer1Callback) # type: ignore
        rospy.Timer(rospy.Duration(0.05), self.timer2Callback) # type: ignore
        rospy.spin()


    def diagCallback(self, msg:DiagnosticArray):
        self.current_stamp = msg.header.stamp.to_sec()

        for state in msg.status: # type: ignore
            if state.name not in self.diaglist:
                status = Status(state, msg.header)
                self.diaglist[state.name] = status
            else:
                status = self.diaglist[state.name]
                status.update(state, msg.header)


    def timer1Callback(self, e):
        tsize = os.get_terminal_size()
        self.rows    = tsize.lines
        self.columns = tsize.columns

        self.checkDiagList()
        self.printDiagList()

        print('\r' + self.user_msg, end='')


    def checkDiagList(self):
        if len(self.diaglist) == 0:
            os.system('clear')
            print(f'Waiting diagnostics msg... [{self.topic}]')
            return

        for status in self.diaglist.values():
            status.ping()


    def printDiagList(self):
        if len(self.diaglist) == 0:
            return

        os.system('clear')

        natsort_key = natsort_keygen()
        sort_diaglist = natsorted(self.diaglist.items(),
                                  key=lambda x:(natsort_key(x[1].level), natsort_key(x[1].node_name)),
                                  reverse=True)

        namelen = 0
        for _, status in sort_diaglist:
            if self.grep and not re.search(self.grep, status.name):
                continue
            nlen = len(status.name)
            if nlen > namelen:
                namelen = nlen

        dt = datetime.fromtimestamp(self.current_stamp)
        self.printLine()
        print(f' stamp : {self.current_stamp:<20} ({dt:%Y/%m/%d %H:%M:%S})')
        self.printLine()
        header = f'\033[37;44m LEVEL   {"NODE_NAME: DIAG_NAME":<{namelen}} : MESSAGE'
        print(f"{header:<{self.columns}}{N}")

        contents = []
        for _, status in sort_diaglist:
            status:Status
            if self.grep and not re.search(self.grep, status.name):
                continue
            level = getLevelText(status.level)
            contents.append(f' {level} {status.name:<{namelen}} : {status.message}')

            if status.values and self.verbose:
                contents.append('')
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
                    contents.append(f'         [ {item.key:<{keylen}} | {item.value:<{vallen}} ]')

            if self.verbose:
                contents.append(A+('―'*self.columns))

        self.printScrollContents(contents, reservelen=8)
        self.printLine()
        if self.grep:
            print(f'Filter == \'{self.grep}\'   | [R] Reset Filter, [V] Show/Hide verbose info')
        else:
            print('[F] Filter Names, [V] Show/Hide verbose info')


    def printScrollContents(self, contents:list, reservelen=0):
        contents_area = self.rows - reservelen
        max_offset = max(len(contents) - contents_area, 0)

        if self.conts_offset < 0:
            self.conts_offset = 0
        elif self.conts_offset > max_offset:
            self.conts_offset = max_offset

        idx = 0
        for text in contents:
            if idx >= self.conts_offset and idx < (contents_area + self.conts_offset):
                if len(text) > self.columns:
                    text = text[:self.columns] + N
                print(text)
            idx += 1


    def printLine(self, char:str='―', col:str=''):
        if col:
            print(col + (char*self.columns) + N)
        else:
            print(char * self.columns)


    def timer2Callback(self, e):
        key = getch()

        if key == '\x1b':
            self.keymode = ESC
            self.keybuff = key
            self.user_msg = ''
            print('\r' + self.user_msg, end='')
            return

        if self.keymode == ESC:
            if key == '[':
                self.keybuff += key
                return
            elif key == 'A' or key == 'B':
                self.keybuff += key
                if self.keybuff == '\x1b[A':
                    self.conts_offset -= 1
                elif self.keybuff == '\x1b[B':
                    self.conts_offset += 1

                self.printDiagList()
                return
            else:
                self.keymode = OFF
                self.keybuff = ''

        if self.keymode == OFF and re.match(r'f', key):
            self.keymode = GREP
            self.keybuff = self.grep
            self.user_msg = f'filter > {self.keybuff}'
            print('\r' + self.user_msg, end='')
            return

        if self.keymode == GREP:
            if key == '\n':
                self.grep = self.keybuff
                self.keymode = OFF
                self.keybuff = ''
                self.user_msg = ''
            elif key == '\x7f':
                self.keybuff = self.keybuff[:-1]
                self.user_msg = f'filter > {self.keybuff}'
            else:
                self.keybuff += key
                self.user_msg = f'filter > {self.keybuff}'
            print('\r' + self.user_msg, end='')
            return

        if self.keymode == OFF:
            self.user_msg = ''
            print('\r' + self.user_msg, end='')

        if self.grep and key == 'r':
            self.grep = ''
            self.verbose = False
            return

        if key == 'v':
            self.verbose = not self.verbose
            return


if __name__ == '__main__':
    CRuntimeMonitor()
    termios.tcsetattr(FD, termios.TCSAFLUSH, INIT_ATTR)
