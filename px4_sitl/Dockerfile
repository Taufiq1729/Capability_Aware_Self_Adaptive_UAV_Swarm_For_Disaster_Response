FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV ROS_DISTRO=humble
ENV ROS_LOCALHOST_ONLY=1
ENV RMW_IMPLEMENTATION=rmw_cyclonedds_cpp

# 1. Core utilities & ROS 2 Humble repository
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl gnupg2 lsb-release ca-certificates git build-essential cmake ninja-build \
    python3-pip wget sudo \
    && curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
       -o /usr/share/keyrings/ros-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] \
       http://packages.ros.org/ros2/ubuntu jammy main" > /etc/apt/sources.list.d/ros2.list \
    && apt-get update && apt-get install -y --no-install-recommends \
       ros-humble-ros-base \
       ros-humble-rmw-cyclonedds-cpp \
       python3-colcon-common-extensions \
       python3-vcstool \
    && rm -rf /var/lib/apt/lists/*

# 2. Micro-XRCE-DDS Agent v2.4.2 (pin Fast-DDS tag v2.12.2 where upstream removed 2.12.x)
WORKDIR /opt
RUN git clone --depth 1 --branch v2.4.2 https://github.com/eProsima/Micro-XRCE-DDS-Agent.git \
    && cd Micro-XRCE-DDS-Agent \
    && grep -rl '2\.12\.x' . | xargs sed -i 's/2\.12\.x/v2.12.2/g' \
    && mkdir build && cd build \
    && cmake .. && make -j$(nproc) && make install && ldconfig

# 3. px4_msgs (release/1.15)
WORKDIR /opt/ros2_ws/src
RUN git clone --depth 1 --branch release/1.15 https://github.com/PX4/px4_msgs.git
WORKDIR /opt/ros2_ws
RUN /bin/bash -c "source /opt/ros/humble/setup.bash && colcon build --symlink-install"

# 4. PX4-Autopilot v1.15.2 (SITL + Gazebo Harmonic, build binary without launching GUI)
WORKDIR /opt
RUN git clone --depth 1 --branch v1.15.2 https://github.com/PX4/PX4-Autopilot.git --recursive \
    && bash /opt/PX4-Autopilot/Tools/setup/ubuntu.sh --no-nuttx

RUN cd /opt/PX4-Autopilot && make px4_sitl_default -j$(nproc)

# 5. Python ML/Control runtime for SAFE-SWARM shadow & closed-loop ROS 2 node
RUN pip3 install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.5.1 \
    && pip3 install --no-cache-dir numpy scipy scikit-learn networkx

COPY launch_sitl_single.sh launch_sitl_multi.sh /opt/sitl/
RUN chmod +x /opt/sitl/*.sh

WORKDIR /opt/PX4-Autopilot
CMD ["/opt/sitl/launch_sitl_single.sh"]
