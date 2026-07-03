import jkrc
import ruckig
import time
import math
import numpy as np

class RobotControl:
    def __init__(self, robot_ip="192.168.10.90"):
        self.robot = jkrc.RC(robot_ip)
        self.robot.login()

        print("[ROBOT] login success")

        self.robot.power_on()
        self.robot.enable_robot()

        print("[ROBOT] robot enabled")

        self.dof = 6
        self.dt = 0.008
        self.Kp = 0.2
        self.Kd = 0.9

        # ===== 动力学补偿（简化模型）=====
        self.gravity_comp = True

        self.otg = None
        self.inp = None
        self.out = None
    def joint_move(self, joint_pos, move_mode, is_block, speed):
        return self.robot.joint_move(joint_pos, move_mode, is_block, speed)

    def linear_move(self, end_pos, move_mode, is_block, speed):
        return self.robot.linear_move(end_pos, move_mode, is_block, speed)

    def get_q(self):
        ret = self.robot.get_joint_position()
        if ret[0] == 0:
            return ret[1]
        raise RuntimeError("get_q failed")
    def jacobian(self, q, eps=1e-6):
        J = np.zeros((6, 6))
        fk0 = self.forward_kinematics(q)

        for i in range(6):
            dq = q.copy()
            dq[i] += eps

            fk1 = self.forward_kinematics(dq)

            J[:, i] = (np.array(fk1) - np.array(fk0)) / eps

        return J
    def ik_solver(self, x_target, q_init, max_iter=20):
        q = np.array(q_init, dtype=float)
        for i in range(max_iter):
            x = np.array(self.forward_kinematics(q))
            error = np.array(x_target) - x
            if np.linalg.norm(error) < 1e-4:
                break
            J = self.jacobian(q)
            lam = 0.01
            J_inv = np.linalg.inv(J.T @ J + lam * np.eye(6)) @ J.T
            dq = J_inv @ error
            q += dq
        return q.tolist()
    def servo_tcp_move(self, target_tcp):
        """
        target_tcp = [x, y, z, rx, ry, rz]
        """

        print("[TCP] ultimate control start")

        self.otg = ruckig.Ruckig(6, self.dt)
        self.inp = ruckig.InputParameter(6)
        self.out = ruckig.OutputParameter(6)

        # 当前关节
        q0 = self.get_q()

        self.inp.current_position = q0
        self.inp.current_velocity = [0]*6
        self.inp.current_acceleration = [0]*6

        # 注意：这里假设 target_tcp 已经是 IK 后关节（简化）
        # 👉 工业版本应接 IK solver
        self.inp.target_position = target_tcp
        self.inp.target_velocity = [0]*6
        self.inp.target_acceleration = [0]*6

        self.inp.max_velocity = [1.5]*6
        self.inp.max_acceleration = [1.0]*6
        self.inp.max_jerk = [0.5]*6

        self.robot.servo_move_enable(True)

        print("[TCP] impedance + dynamics enabled")

        try:
            while True:
                result = self.otg.update(self.inp, self.out)

                q_ref = self.out.new_position
                v_ref = self.out.new_velocity

                q = self.get_q()

                v = [
                    (q[i] - self.inp.current_position[i]) / self.dt
                    for i in range(6)
                ]
                gravity = [0.0]*6

                if self.gravity_comp:
                    gravity = self._gravity_model(q)

                q_cmd = []

                for i in range(6):

                    pos_err = q_ref[i] - q[i]
                    vel_err = v_ref[i] - v[i]

                    # 阻抗控制（核心）
                    impedance = self.Kp * pos_err + self.Kd * vel_err

                    # 动力学补偿
                    q_cmd_i = q_ref[i] + impedance + gravity[i]

                    q_cmd.append(q_cmd_i)

                # ======================
                # 5️⃣ 转INCR控制
                # ======================
                dq = [q_cmd[i] - q[i] for i in range(6)]

                self.robot.servo_j(
                    joint_pos=dq,
                    move_mode=1,
                    step_num=1
                )

                # ======================
                # 6️⃣ 更新状态
                # ======================
                self.inp.current_position = q
                self.inp.current_velocity = v
                self.inp.current_acceleration = [0]*6

                time.sleep(self.dt)

                if result != ruckig.Result.Working:
                    break

        finally:
            self.robot.servo_move_enable(False)
            print("[TCP] stop")
    def _gravity_model(self, q):
        """
        非严格动力学，仅用于稳定补偿
        """

        g = 9.81

        return [
            0.02 * math.sin(q[0]),
            0.02 * math.sin(q[1]),
            0.01 * math.sin(q[2]),
            0.0,
            0.0,
            0.0
        ]

if __name__ == "__main__":

    robot = RobotControl()

    # TCP目标（示例）
    target_tcp = [2.5, -1.0, 1.5, -1.0, -0.3, 1.0]

    robot.servo_tcp_move(target_tcp)